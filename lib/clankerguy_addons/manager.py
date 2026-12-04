"""Core addon loading and execution engine for ClankerGuy bots."""

from __future__ import annotations

import ast
import builtins as py_builtins
import logging
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import re
import threading

import yaml


class AddonRuntimeError(RuntimeError):
    """Raised when an addon cannot be loaded or executed safely."""


@dataclass
class AddonStatus:
    name: str
    path: str
    loaded: bool
    rule_count: int
    trusted: bool
    error: Optional[str] = None


@dataclass
class AddonContext:
    text: str
    sender: str
    user_id: str
    data: Dict[str, Any]
    command_prefix: str
    addon_name: str
    is_admin: bool
    trusted: bool
    _send_reply: Callable[[str, Optional[str]], None]
    _dispatch_call: Callable[["AddonContext", str], None]
    _save_content: Callable[[str, str, Optional[int], bool], None]
    _update_profile: Callable[[str, str], None]
    _push_raw: Callable[[Dict[str, Any]], None]
    _role_checker: Callable[[str, str, Optional[str]], bool]
    _pull_raw: Callable[[str], Any]
    _addon_dir: Path

    @property
    def text_lower(self) -> str:
        return (self.text or "").lower()

    def reply(self, message: str, image_url: Optional[str] = None) -> None:
        self._send_reply(message, image_url)

    def call(self, command_text: str) -> None:
        self._dispatch_call(self, command_text)

    def push(self, payload: Dict[str, Any]) -> None:
        if not self.trusted:
            raise AddonRuntimeError(f"Addon '{self.addon_name}' is not trusted to use push(...)")
        self._push_raw(payload)

    def pull(self, path: str) -> Any:
        """GET path from the GroupMe API (e.g. "groups/{group_id}") and return the parsed 'response' payload."""
        if not self.trusted:
            raise AddonRuntimeError(f"Addon '{self.addon_name}' is not trusted to use pull(...)")
        return self._pull_raw(path)

    def save(self, info: str, location: str, line: Optional[int] = None, overwrite: bool = False) -> None:
        if not self.trusted:
            raise AddonRuntimeError(f"Addon '{self.addon_name}' is not trusted to use save(...)")
        self._save_content(info, location, line, overwrite)

    def update(self, value: str, mode: str) -> None:
        if not self.trusted:
            raise AddonRuntimeError(f"Addon '{self.addon_name}' is not trusted to use update(...)")
        if mode not in {"name", "profile"}:
            raise AddonRuntimeError("update mode must be 'name' or 'profile'")
        self._update_profile(value, mode)

    def has_role(self, role_name: str) -> bool:
        addon_roles_file = None
        for candidate in ("roles.json", "roles.yaml"):
            candidate_path = self._addon_dir / candidate
            if candidate_path.exists():
                addon_roles_file = str(candidate_path)
                break
        return self._role_checker(self.user_id, role_name, addon_roles_file)


@dataclass(frozen=True)
class CGAContextView:
    """Restricted read-only context exposed to .cga code as ctx."""

    text: str
    sender: str
    user_id: str
    data: Mapping[str, Any]
    command_prefix: str
    addon_name: str
    is_admin: bool
    trusted: bool

    @property
    def text_lower(self) -> str:
        return (self.text or "").lower()


@dataclass
class _Rule:
    pattern: str
    handler: Callable[[AddonContext], None]
    cmd: bool = False
    cmd_prefix_override: Optional[str] = None
    store_var: Optional[str] = None

    def matches(self, text: str, default_prefix: str) -> bool:
        haystack = text or ""
        if self.cmd:
            prefix = self.cmd_prefix_override if self.cmd_prefix_override is not None else default_prefix
            candidate = f"{prefix}{self.pattern}".strip()
            lowered = haystack.strip().lower()
            target = candidate.lower()
            return lowered == target or lowered.startswith(target + " ")

        if self.pattern.startswith("r/") and self.pattern.endswith("/") and len(self.pattern) > 3:
            return re.search(self.pattern[2:-1], haystack, flags=re.IGNORECASE) is not None
        return self.pattern.lower() in haystack.lower()


@dataclass
class _AddonDefinition:
    name: str
    path: Path
    trusted: bool
    rules: List[_Rule] = field(default_factory=list)
    reply_rules: List[_Rule] = field(default_factory=list)
    prefix: Optional[str] = None
    command_prefix: Optional[str] = None
    inhibited: List[str] = field(default_factory=list)
    help_category: Optional[str] = None
    help_commands: Dict[str, str] = field(default_factory=dict)


@dataclass
class _PendingAddon:
    path: Path
    metadata: Dict[str, Any]
    source_name: str
    requires: List[str] = field(default_factory=list)


class AddonBuilder:
    """Builder exposed to each addon module during register(addon)."""

    def __init__(self, name: str, path: Path, trusted: bool = False) -> None:
        self.name = name
        self.path = path
        self.trusted = trusted
        self.prefix: Optional[str] = None
        self.command_prefix: Optional[str] = None
        self.inhibited: List[str] = []
        self.help_category: Optional[str] = None
        self.help_commands: Dict[str, str] = {}
        self._rules: List[_Rule] = []
        self._reply_rules: List[_Rule] = []

    def hear(
        self,
        pattern: str,
        *,
        cmd: bool = False,
        cmd_prefix: Optional[str] = None,
        store_var: Optional[str] = None,
    ) -> Callable[[Callable[[AddonContext], None]], Callable[[AddonContext], None]]:
        def decorator(func: Callable[[AddonContext], None]) -> Callable[[AddonContext], None]:
            self._rules.append(
                _Rule(pattern=pattern, handler=func, cmd=cmd, cmd_prefix_override=cmd_prefix, store_var=store_var)
            )
            return func

        return decorator

    def add_rule(
        self,
        pattern: str,
        handler: Callable[[AddonContext], None],
        *,
        cmd: bool = False,
        cmd_prefix: Optional[str] = None,
        store_var: Optional[str] = None,
        on_reply: bool = False,
    ) -> None:
        if on_reply and (not self.trusted or cmd):
            raise AddonRuntimeError("Reply listeners require a trusted addon and cannot use -cmd")
        rules = self._reply_rules if on_reply else self._rules
        rules.append(
            _Rule(pattern=pattern, handler=handler, cmd=cmd, cmd_prefix_override=cmd_prefix, store_var=store_var)
        )

    def build(self) -> _AddonDefinition:
        return _AddonDefinition(
            name=self.name,
            path=self.path,
            trusted=self.trusted,
            rules=list(self._rules),
            reply_rules=list(self._reply_rules),
            prefix=self.prefix,
            command_prefix=self.command_prefix,
            inhibited=self.inhibited,
            help_category=self.help_category,
            help_commands=dict(self.help_commands),
        )


class AddonManager:
    _UNTRUSTED_CGA_BLOCKED_IMPORTS = {
        "builtins",
        "ctypes",
        "importlib",
        "inspect",
        "os",
        "pathlib",
        "shutil",
        "socket",
        "subprocess",
        "sys",
    }

    def __init__(
        self,
        addons_dir: str,
        command_prefix: str,
        admin_ids: Sequence[str],
        send_reply: Callable[[str, Optional[str]], None],
        execute_command: Callable[[str], None],
        save_content: Callable[[str, str, Optional[int], bool], None],
        update_profile: Callable[[str, str], None],
        push_raw: Callable[[Dict[str, Any]], None],
        role_checker: Callable[[str, str, Optional[str]], bool],
        pull_raw: Callable[[str], Any],
    ) -> None:
        self.addons_dir = Path(addons_dir)
        self.command_prefix = command_prefix
        self.admin_ids: Set[str] = set(str(uid) for uid in admin_ids)
        self._send_reply = send_reply
        self._execute_command = execute_command
        self._save_content = save_content
        self._update_profile = update_profile
        self._push_raw = push_raw
        self._role_checker = role_checker
        self._pull_raw = pull_raw
        self._addons: List[_AddonDefinition] = []
        self._errors: Dict[str, str] = {}
        # Cross-addon command registry: "<addon_prefix>_<pattern>" -> (addon, rule)
        self._command_registry: Dict[str, Tuple[_AddonDefinition, _Rule]] = {}
        # Inhibited command key -> name of the addon that inhibited it
        self._inhibited_registry: Dict[str, str] = {}
        # Pending wait() callbacks keyed by user_id.
        self._pending_waits: Dict[str, Tuple[_AddonDefinition, Callable[[AddonContext], Optional[bool]]]] = {}
        self._state_lock = threading.RLock()
        self._reply_runtime = threading.local()
        self._maintenance_reason: Optional[str] = None

    def start_maintenance(self, reason: str = "maintenance") -> None:
        """Pause addon dispatch while performing in-place updates."""
        with self._state_lock:
            self._maintenance_reason = str(reason or "maintenance")
            # Clear pending waits so stale callbacks do not fire after reloads.
            self._pending_waits.clear()

    def stop_maintenance(self) -> None:
        with self._state_lock:
            self._maintenance_reason = None

    def is_in_maintenance(self) -> bool:
        with self._state_lock:
            return self._maintenance_reason is not None

    def load_all(self) -> None:
        with self._state_lock:
            self._addons = []
            self._errors = {}

            if not self.addons_dir.exists():
                self.addons_dir.mkdir(parents=True, exist_ok=True)
                return

            pending: List[_PendingAddon] = []

            # Top-level loose addon files (no folder wrapping them)
            for path in sorted(self.addons_dir.glob("*.py")) + sorted(self.addons_dir.glob("*.cga")):
                if path.name.startswith("__") or path.name.endswith(".py.example"):
                    continue
                metadata = self._read_addon_metadata(path.parent)
                pending.append(
                    _PendingAddon(
                        path=path,
                        metadata=metadata,
                        source_name=str(path.name),
                        requires=self._read_addon_requires(metadata),
                    )
                )

            # Addon folders
            for entry in sorted(self.addons_dir.iterdir()):
                if not entry.is_dir():
                    continue

                metadata = self._read_addon_metadata(entry)
                main_file = metadata.get("MAIN_FILE")
                if main_file:
                    main_path = entry / main_file
                    if not main_path.exists():
                        self._errors[f"{entry.name}/{main_file}"] = "AddonRuntimeError: MAIN_FILE not found"
                        continue
                    pending.append(
                        _PendingAddon(
                            path=main_path,
                            metadata=metadata,
                            source_name=str(entry.name),
                            requires=self._read_addon_requires(metadata),
                        )
                    )
                    continue

                # No MAIN_FILE declared: fall back to loading every addon file found in the folder
                for path in sorted(entry.rglob("*.py")) + sorted(entry.rglob("*.cga")):
                    if path.name.startswith("__") or path.name.endswith(".py.example"):
                        continue

                    # Folder-level metadata still applies in this fallback mode.
                    pending.append(
                        _PendingAddon(
                            path=path,
                            metadata=metadata,
                            source_name=str(entry.name),
                            requires=self._read_addon_requires(metadata),
                        )
                    )

            for item in self._resolve_pending_addons(pending):
                self._load_single(item.path, metadata=item.metadata)

            self._build_registries()

    def reload_all(self) -> None:
        self.load_all()

    def _build_registries(self) -> None:
        self._command_registry = {}
        self._inhibited_registry = {}

        for addon in self._addons:
            if not addon.prefix:
                continue
            for rule in addon.rules:
                if not rule.cmd:
                    continue
                key = f"{addon.prefix}_{rule.pattern}".lower()
                self._command_registry[key] = (addon, rule)

        for addon in self._addons:
            for command_name in addon.inhibited:
                key = str(command_name).strip().lower()
                if key:
                    self._inhibited_registry[key] = addon.name

    def _load_single(self, path: Path, metadata: Optional[Dict[str, Any]] = None) -> None:
        module_name = f"clankerguy_addon_{path.stem}"
        metadata = metadata or self._read_addon_metadata(path.parent)
        try:
            if path.suffix.lower() == ".cga":
                try:
                    module = self._load_module_from_source(path, module_name)
                    addon = self._build_from_module(path, module, metadata=metadata)
                except (SyntaxError, AddonRuntimeError):
                    source = path.read_text(encoding="utf-8")
                    addon = self._build_from_cga(path, source, metadata=metadata)
            else:
                module = self._load_module_from_source(path, module_name)
                addon = self._build_from_module(path, module, metadata=metadata)
            self._addons.append(addon)
        except Exception as exc:  # pragma: no cover - defensive fallback
            rel = str(path.relative_to(self.addons_dir)) if path.is_relative_to(self.addons_dir) else path.name
            self._errors[rel] = f"{type(exc).__name__}: {exc}"

    def _pending_identifier_set(self, item: _PendingAddon) -> Set[str]:
        values: Set[str] = set()
        metadata = item.metadata or {}

        declared_name = metadata.get("ADDON_NAME")
        declared_prefix = metadata.get("ADDON_PREFIX")
        if declared_name:
            values.add(str(declared_name).strip().lower())
        if declared_prefix:
            values.add(str(declared_prefix).strip().lower())

        values.add(item.path.stem.strip().lower())
        values.add(item.source_name.strip().lower())
        return {v for v in values if v}

    def _resolve_pending_addons(self, pending: List[_PendingAddon]) -> List[_PendingAddon]:
        if not pending:
            return []

        id_to_indexes: Dict[str, List[int]] = {}
        for idx, item in enumerate(pending):
            for token in self._pending_identifier_set(item):
                id_to_indexes.setdefault(token, []).append(idx)

        dep_indexes: Dict[int, List[int]] = {idx: [] for idx in range(len(pending))}
        disabled_indexes: Set[int] = set()

        for idx, item in enumerate(pending):
            rel = str(item.path.relative_to(self.addons_dir)) if item.path.is_relative_to(self.addons_dir) else item.path.name
            for raw_dep in item.requires:
                dep = str(raw_dep or "").strip().lower()
                if not dep:
                    continue
                targets = id_to_indexes.get(dep, [])
                if not targets:
                    self._errors[rel] = f"AddonRuntimeError: required addon '{raw_dep}' was not found"
                    disabled_indexes.add(idx)
                    continue
                if len(targets) > 1:
                    self._errors[rel] = f"AddonRuntimeError: required addon '{raw_dep}' is ambiguous"
                    disabled_indexes.add(idx)
                    continue
                dep_indexes[idx].append(targets[0])

        # Topological ordering with cycle detection among non-disabled addons.
        order: List[int] = []
        visiting: Set[int] = set()
        visited: Set[int] = set()

        def visit(node: int) -> None:
            if node in visited or node in disabled_indexes:
                return
            if node in visiting:
                rel = str(pending[node].path.relative_to(self.addons_dir)) if pending[node].path.is_relative_to(self.addons_dir) else pending[node].path.name
                self._errors[rel] = "AddonRuntimeError: circular addon dependency detected"
                disabled_indexes.add(node)
                return

            visiting.add(node)
            for dep in dep_indexes.get(node, []):
                visit(dep)
                if dep in disabled_indexes:
                    rel = str(pending[node].path.relative_to(self.addons_dir)) if pending[node].path.is_relative_to(self.addons_dir) else pending[node].path.name
                    if rel not in self._errors:
                        self._errors[rel] = f"AddonRuntimeError: required addon for '{pending[node].path.name}' failed to load"
                    disabled_indexes.add(node)
            visiting.discard(node)
            if node not in disabled_indexes:
                visited.add(node)
                order.append(node)

        for idx in range(len(pending)):
            visit(idx)

        return [pending[idx] for idx in order if idx not in disabled_indexes]

    def _load_module_from_source(self, path: Path, module_name: str) -> ModuleType:
        source = path.read_text(encoding="utf-8")
        code = compile(source, str(path), "exec")
        module = ModuleType(module_name)
        module.__file__ = str(path)
        exec(code, module.__dict__)
        return module

    def _build_from_module(
        self,
        path: Path,
        module: ModuleType,
        metadata: Optional[Dict[str, str]] = None,
    ) -> _AddonDefinition:
        metadata = metadata or {}
        register = getattr(module, "register", None)
        if not callable(register):
            raise AddonRuntimeError("Addon must export register(addon)")

        trusted = self._metadata_bool(metadata.get("TRUSTED"), default=bool(getattr(module, "TRUSTED", False)))
        display_name = str(metadata.get("ADDON_NAME") or getattr(module, "ADDON_NAME", path.stem))
        builder = AddonBuilder(name=display_name, path=path, trusted=trusted)
        builder.prefix = metadata.get("ADDON_PREFIX") or getattr(module, "ADDON_PREFIX", None)
        builder.command_prefix = metadata.get("COMMAND_PREFIX")
        builder.help_category, builder.help_commands = self._extract_help_metadata(metadata)
        register(builder)
        definition = builder.build()
        if not definition.rules and not definition.reply_rules:
            raise AddonRuntimeError("Addon has no hear(...) rules")
        return definition

    def _build_from_cga(
        self,
        path: Path,
        source: str,
        metadata: Optional[Dict[str, str]] = None,
    ) -> _AddonDefinition:
        metadata = metadata or {}
        display_name = str(metadata.get("ADDON_NAME") or path.stem)
        trusted = self._metadata_bool(metadata.get("TRUSTED"), default=False)
        builder = AddonBuilder(name=display_name, path=path, trusted=trusted)
        builder.prefix = metadata.get("ADDON_PREFIX")
        builder.command_prefix = metadata.get("COMMAND_PREFIX")
        builder.help_category, builder.help_commands = self._extract_help_metadata(metadata)

        preamble, rules = self._parse_cga_rules(source)
        if not rules:
            raise AddonRuntimeError("No hear(...) blocks found in CGA addon")

        inhibited_commands: List[str] = []

        def _inhibit(command_name: str) -> None:
            inhibited_commands.append(str(command_name))

        addon_scope: Dict[str, Any] = {
            "__builtins__": self._build_cga_builtins(trusted=trusted, addon_name=display_name),
            "__file__": str(path),
            "inhibit": _inhibit,
        }
        wait_addon_ref = _AddonDefinition(
            name=display_name,
            path=path,
            trusted=trusted,
            prefix=builder.prefix,
            command_prefix=builder.command_prefix,
        )
        # Top-level code (imports, constants) outside hear(...) blocks runs once and is shared by every rule
        preamble_code = compile(preamble, str(path), "exec")
        exec(preamble_code, addon_scope, addon_scope)

        for pattern, cmd, cmd_prefix, store_var, on_reply, body in rules:
            code = compile(self._transpile_cga_block(body), str(path), "exec")

            def _make_handler(
                compiled_code: Any,
                store_name: Optional[str],
                rule_pattern: str,
                rule_cmd: bool,
                rule_cmd_prefix: Optional[str],
                rule_addon: _AddonDefinition,
            ):
                def _handler(ctx: AddonContext) -> None:
                    passthrough = False
                    cga_ctx = self._build_cga_context_view(ctx)

                    def _reply(message: Any, image_url: Optional[str] = None) -> None:
                        ctx.reply(str(message), image_url=image_url)

                    def _call(command_text: str) -> None:
                        ctx.call(command_text)

                    def _call_cmd(command_text: str, prefix: Optional[str] = None) -> None:
                        use_prefix = prefix if prefix is not None else ctx.command_prefix
                        ctx.call(f"{use_prefix}{command_text}")

                    def _push(payload: Dict[str, Any]) -> None:
                        ctx.push(payload)

                    def _pull(path: str) -> Any:
                        return ctx.pull(path)

                    def _save(info: str, location: str, line: Optional[int] = None) -> None:
                        ctx.save(info, location, line=line, overwrite=False)

                    def _save_overwrite(info: str, location: str, line: Optional[int] = None) -> None:
                        ctx.save(info, location, line=line, overwrite=True)

                    def _update(value: str, mode: str) -> None:
                        ctx.update(value, mode)

                    def _pass_through() -> None:
                        nonlocal passthrough
                        passthrough = True

                    def _cga_msg_eq(actual: Any, expected: Any) -> bool:
                        return str(actual or "").strip().lower() == str(expected or "").strip().lower()

                    def _wait(wait_source: str) -> None:
                        wait_code = compile(str(wait_source or "pass"), str(path), "exec")

                        def _wait_handler(wait_ctx: AddonContext) -> Optional[bool]:
                            wait_passthrough = False
                            wait_view = self._build_cga_context_view(wait_ctx)

                            def _wait_reply(message: Any, image_url: Optional[str] = None) -> None:
                                wait_ctx.reply(str(message), image_url=image_url)

                            def _wait_call(command_text: str) -> None:
                                wait_ctx.call(command_text)

                            def _wait_call_cmd(command_text: str, prefix: Optional[str] = None) -> None:
                                use_prefix = prefix if prefix is not None else wait_ctx.command_prefix
                                wait_ctx.call(f"{use_prefix}{command_text}")

                            def _wait_push(payload: Dict[str, Any]) -> None:
                                wait_ctx.push(payload)

                            def _wait_pull(path_text: str) -> Any:
                                return wait_ctx.pull(path_text)

                            def _wait_save(info: str, location: str, line: Optional[int] = None) -> None:
                                wait_ctx.save(info, location, line=line, overwrite=False)

                            def _wait_save_overwrite(info: str, location: str, line: Optional[int] = None) -> None:
                                wait_ctx.save(info, location, line=line, overwrite=True)

                            def _wait_update(value: str, mode: str) -> None:
                                wait_ctx.update(value, mode)

                            def _wait_pass_through() -> None:
                                nonlocal wait_passthrough
                                wait_passthrough = True

                            def _wait_get_text() -> str:
                                return str(wait_ctx.text or "")

                            def _wait_get_sender() -> str:
                                return str(wait_ctx.sender or "")

                            def _wait_get_user_id() -> str:
                                return str(wait_ctx.user_id or "")

                            def _wait_get_group_id() -> str:
                                if isinstance(wait_view.data, Mapping):
                                    return str(wait_view.data.get("group_id") or "")
                                return ""

                            def _wait_get_message_id() -> str:
                                if isinstance(wait_view.data, Mapping):
                                    return str(wait_view.data.get("id") or "")
                                return ""

                            def _wait_get_args() -> str:
                                return str(wait_message).strip()

                            wait_message = str(wait_ctx.text or "")
                            wait_symbols = {
                                "ctx": wait_view,
                                "reply": _wait_reply,
                                "call": _wait_call,
                                "call_cmd": _wait_call_cmd,
                                "push": _wait_push,
                                "pull": _wait_pull,
                                "save": _wait_save,
                                "save_overwrite": _wait_save_overwrite,
                                "update": _wait_update,
                                "hasRole": wait_ctx.has_role,
                                "hasArgs": bool(wait_message.strip()),
                                "passThrough": _wait_pass_through,
                                "pass_through": _wait_pass_through,
                                "wait": _wait,
                                "inhibit": _inhibit,
                                "_cga_msg_eq": _cga_msg_eq,
                                # direct CGA-native context values
                                "text": wait_message,
                                "sender": str(wait_view.sender or ""),
                                "userId": str(wait_view.user_id or ""),
                                "groupId": _wait_get_group_id(),
                                "messageId": _wait_get_message_id(),
                                "commandPrefix": str(wait_view.command_prefix or ""),
                                "addonName": str(wait_view.addon_name or ""),
                                "isAdmin": bool(wait_view.is_admin),
                                "isTrusted": bool(wait_view.trusted),
                                "args": str(wait_message).strip(),
                                "data": wait_view.data,
                                # direct helper getters
                                "getText": _wait_get_text,
                                "getSender": _wait_get_sender,
                                "getUserId": _wait_get_user_id,
                                "getGroupId": _wait_get_group_id,
                                "getMessageId": _wait_get_message_id,
                                "getArgs": _wait_get_args,
                                # support both spellings
                                "recievedMsg": wait_message,
                                "receivedMsg": wait_message,
                            }
                            addon_scope.update(wait_symbols)
                            exec(wait_code, addon_scope, addon_scope)
                            if wait_passthrough:
                                return False
                            return True

                        self._pending_waits[str(ctx.user_id)] = (rule_addon, _wait_handler)

                    has_args = self._compute_has_args(
                        text=ctx.text,
                        pattern=rule_pattern,
                        is_cmd=rule_cmd,
                        default_prefix=ctx.command_prefix,
                        cmd_prefix_override=rule_cmd_prefix,
                    )
                    command_args = self._compute_command_args(
                        text=ctx.text,
                        pattern=rule_pattern,
                        is_cmd=rule_cmd,
                        default_prefix=ctx.command_prefix,
                        cmd_prefix_override=rule_cmd_prefix,
                    )

                    def _get_text() -> str:
                        return str(ctx.text or "")

                    def _get_sender() -> str:
                        return str(ctx.sender or "")

                    def _get_user_id() -> str:
                        return str(ctx.user_id or "")

                    def _get_group_id() -> str:
                        if isinstance(cga_ctx.data, Mapping):
                            return str(cga_ctx.data.get("group_id") or "")
                        return ""

                    def _get_message_id() -> str:
                        if isinstance(cga_ctx.data, Mapping):
                            return str(cga_ctx.data.get("id") or "")
                        return ""

                    def _get_args() -> str:
                        return str(command_args or "")

                    runtime_symbols = {
                        "ctx": cga_ctx,
                        "reply": _reply,
                        "call": _call,
                        "call_cmd": _call_cmd,
                        "push": _push,
                        "pull": _pull,
                        "save": _save,
                        "save_overwrite": _save_overwrite,
                        "update": _update,
                        "hasRole": ctx.has_role,
                        "hasArgs": has_args,
                        "passThrough": _pass_through,
                        "pass_through": _pass_through,
                        "wait": _wait,
                        "_cga_msg_eq": _cga_msg_eq,
                        "inhibit": _inhibit,
                        # direct CGA-native context values
                        "text": str(cga_ctx.text or ""),
                        "sender": str(cga_ctx.sender or ""),
                        "userId": str(cga_ctx.user_id or ""),
                        "groupId": _get_group_id(),
                        "messageId": _get_message_id(),
                        "commandPrefix": str(cga_ctx.command_prefix or ""),
                        "addonName": str(cga_ctx.addon_name or ""),
                        "isAdmin": bool(cga_ctx.is_admin),
                        "isTrusted": bool(cga_ctx.trusted),
                        "args": command_args,
                        "data": cga_ctx.data,
                        # direct helper getters
                        "getText": _get_text,
                        "getSender": _get_sender,
                        "getUserId": _get_user_id,
                        "getGroupId": _get_group_id,
                        "getMessageId": _get_message_id,
                        "getArgs": _get_args,
                    }
                    if store_name:
                        addon_scope.setdefault("vars", {})[store_name] = ctx.text
                    addon_scope.update(runtime_symbols)
                    exec(compiled_code, addon_scope, addon_scope)
                    if passthrough:
                        return False

                return _handler

            builder.add_rule(
                pattern=pattern,
                handler=_make_handler(code, store_var, pattern, cmd, cmd_prefix, wait_addon_ref),
                cmd=cmd,
                cmd_prefix=cmd_prefix,
                store_var=store_var,
                on_reply=on_reply,
            )

        builder.inhibited = inhibited_commands
        return builder.build()

    def _read_addon_metadata(self, addon_dir: Path) -> Dict[str, Any]:
        for file_name in ("addon.yaml", "addon.yml"):
            path = addon_dir / file_name
            if not path.exists():
                continue
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                return {}
            if not isinstance(data, dict):
                return {}
            values: Dict[str, Any] = {}
            for key, value in data.items():
                if isinstance(value, str):
                    value = value.strip().strip("\"'")
                values[str(key).strip().upper()] = value
            return values
        return {}

    def _extract_help_metadata(self, metadata: Dict[str, Any]) -> Tuple[Optional[str], Dict[str, str]]:
        help_category = metadata.get("HELP_CATEGORY")
        help_category = str(help_category).strip() if help_category else None

        raw_commands = metadata.get("HELP_COMMANDS")
        help_commands: Dict[str, str] = {}
        if isinstance(raw_commands, dict):
            help_commands = {str(k): str(v) for k, v in raw_commands.items()}

        return help_category, help_commands

    def _read_addon_requires(self, metadata: Dict[str, Any]) -> List[str]:
        raw_value = metadata.get("REQUIRES")
        if raw_value is None:
            raw_value = metadata.get("REQUIRES_ADDONS")
        if raw_value is None:
            return []

        values: List[str] = []
        if isinstance(raw_value, str):
            values = [part.strip() for part in raw_value.split(",") if part.strip()]
        elif isinstance(raw_value, list):
            values = [str(part).strip() for part in raw_value if str(part).strip()]
        else:
            values = [str(raw_value).strip()]

        normalized: List[str] = []
        seen: Set[str] = set()
        for value in values:
            key = value.lower()
            if key in seen:
                continue
            seen.add(key)
            normalized.append(value)
        return normalized

    def _metadata_bool(self, value: Optional[str], default: bool) -> bool:
        if value is None:
            return default
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    def _parse_cga_rules(self, source: str) -> Tuple[str, List[Tuple[str, bool, Optional[str], Optional[str], bool, str]]]:
        rules: List[Tuple[str, bool, Optional[str], Optional[str], bool, str]] = []
        spans: List[Tuple[int, int]] = []
        cursor = 0
        while True:
            match = re.search(r"\bhear\s*\(", source[cursor:], flags=re.IGNORECASE)
            if not match:
                break
            start = cursor + match.start()

            # Ignore "hear(" occurrences inside comments (e.g. a docstring/comment mentioning hear(...))
            line_start = source.rfind("\n", 0, start) + 1
            if "#" in source[line_start:start]:
                cursor = start + 1
                continue

            open_paren = source.find("(", start)
            close_paren = self._find_matching_delimiter(source, open_paren, "(", ")")
            pattern_expr = source[open_paren + 1:close_paren].strip()
            pattern_val = ast.literal_eval(pattern_expr)
            if not isinstance(pattern_val, str):
                raise AddonRuntimeError("hear(...) expects a string pattern")

            modifier_start = close_paren + 1
            block_open = source.find("{", modifier_start)
            if block_open == -1:
                raise AddonRuntimeError("hear(...) block is missing '{'")
            modifier_text = source[modifier_start:block_open]

            cmd = "-cmd" in modifier_text.lower()
            on_reply = "-reply" in modifier_text.lower()
            cmd_prefix = None
            prefix_match = re.search(r"\(\s*(['\"].*?['\"])\s*\)\s*-cmd", modifier_text, flags=re.IGNORECASE)
            if prefix_match:
                parsed_prefix = ast.literal_eval(prefix_match.group(1))
                cmd_prefix = str(parsed_prefix)

            store_var = None
            store_match = re.search(r"-store\(\s*(['\"].*?['\"])\s*\)", modifier_text, flags=re.IGNORECASE)
            if store_match:
                store_var = str(ast.literal_eval(store_match.group(1)))

            block_close = self._find_matching_delimiter(source, block_open, "{", "}")
            body = source[block_open + 1:block_close]
            rules.append((pattern_val, cmd, cmd_prefix, store_var, on_reply, body))
            spans.append((start, block_close + 1))
            cursor = block_close + 1

        preamble_parts: List[str] = []
        prev_end = 0
        for span_start, span_end in spans:
            preamble_parts.append(source[prev_end:span_start])
            prev_end = span_end
        preamble_parts.append(source[prev_end:])

        return "".join(preamble_parts), rules

    def _find_matching_delimiter(self, text: str, start_index: int, opener: str, closer: str) -> int:
        depth = 0
        quote: Optional[str] = None
        escaped = False
        for idx in range(start_index, len(text)):
            ch = text[idx]
            if quote is not None:
                if escaped:
                    escaped = False
                    continue
                if ch == "\\":
                    escaped = True
                    continue
                if ch == quote:
                    quote = None
                continue

            if ch in {"\"", "'"}:
                quote = ch
                continue

            if ch == opener:
                depth += 1
                continue
            if ch == closer:
                depth -= 1
                if depth == 0:
                    return idx

        raise AddonRuntimeError(f"Could not find matching '{closer}'")

    def _transpile_cga_block(self, body: str) -> str:
        tokens = self._tokenize_cga_block(body)
        return self._transpile_cga_tokens(tokens)

    def _transpile_cga_tokens(self, tokens: List[str]) -> str:
        lines: List[str] = []
        indent = 0
        idx = 0

        while idx < len(tokens):
            token = tokens[idx].strip()
            if not token:
                idx += 1
                continue

            if token == "}":
                indent = max(0, indent - 1)
                idx += 1
                continue

            if token == "{":
                indent += 1
                idx += 1
                continue

            if re.match(r"^wait\s*\(\s*\)\s*$", token):
                if idx + 1 >= len(tokens) or tokens[idx + 1].strip() != "{":
                    raise AddonRuntimeError("wait() is missing '{...}' block")

                depth = 0
                inner_tokens: List[str] = []
                idx += 1  # start at opening brace
                while idx < len(tokens):
                    current = tokens[idx].strip()
                    if current == "{":
                        depth += 1
                        if depth > 1:
                            inner_tokens.append(current)
                    elif current == "}":
                        depth -= 1
                        if depth < 0:
                            raise AddonRuntimeError("Malformed wait() block")
                        if depth == 0:
                            idx += 1
                            break
                        inner_tokens.append(current)
                    else:
                        inner_tokens.append(tokens[idx])
                    idx += 1

                if depth != 0:
                    raise AddonRuntimeError("Could not find matching '}' for wait() block")

                wait_source = self._transpile_cga_tokens(inner_tokens)
                escaped_wait_source = wait_source.replace("\\", "\\\\").replace("'''", "\\'\\'\\'")
                lines.append("    " * indent + f"wait('''{escaped_wait_source}''')")
                continue

            line = self._rewrite_cga_statement(token)
            if line == "else":
                indent = max(0, indent - 1)
                lines.append("    " * indent + "else:")
                indent += 1
                idx += 1
                continue
            if line.startswith("if ") and not line.endswith(":"):
                line = line + ":"
            if line.startswith("elif ") and not line.endswith(":"):
                line = line + ":"

            lines.append("    " * indent + line)
            idx += 1

        if not lines:
            return "pass"
        return "\n".join(lines)

    def _tokenize_cga_block(self, text: str) -> List[str]:
        tokens: List[str] = []
        buf: List[str] = []
        paren_depth = 0
        quote: Optional[str] = None
        escaped = False

        def flush() -> None:
            value = "".join(buf).strip()
            buf.clear()
            if value:
                tokens.append(value)

        for ch in text:
            if quote is not None:
                buf.append(ch)
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == quote:
                    quote = None
                continue

            if ch in {"\"", "'"}:
                quote = ch
                buf.append(ch)
                continue

            if ch == "(":
                paren_depth += 1
                buf.append(ch)
                continue
            if ch == ")":
                paren_depth = max(0, paren_depth - 1)
                buf.append(ch)
                continue

            if paren_depth == 0 and ch in {"{", "}"}:
                flush()
                tokens.append(ch)
                continue

            if paren_depth == 0 and ch in {",", "\n", ";"}:
                flush()
                continue

            buf.append(ch)

        flush()
        return tokens

    def _rewrite_cga_statement(self, statement: str) -> str:
        raw = statement.strip().rstrip(",")
        if raw == "else":
            return "else"

        wait_assign_cond = re.match(
            r"^(if|elif)\s+(recievedMsg|receivedMsg)\s*(==|=)\s*(.+)$",
            raw,
            flags=re.IGNORECASE,
        )
        if wait_assign_cond:
            branch = wait_assign_cond.group(1).lower()
            msg_var = wait_assign_cond.group(2)
            rhs = wait_assign_cond.group(4).strip()
            if rhs.endswith(":"):
                rhs = rhs[:-1].strip()
            if not (
                (rhs.startswith("\"") and rhs.endswith("\""))
                or (rhs.startswith("'") and rhs.endswith("'"))
            ):
                rhs = repr(rhs)
            return f"{branch} _cga_msg_eq({msg_var}, {rhs})"

        if raw.startswith("if hasRole("):
            return raw.replace("hasRole(", "hasRole(", 1)

        call_and_mods = re.match(r"^(?P<call>[A-Za-z_][A-Za-z0-9_]*\s*\(.*\))\s*(?P<mods>.*)$", raw)
        if not call_and_mods:
            return raw

        call_expr = call_and_mods.group("call").strip()
        mods = call_and_mods.group("mods").strip()
        open_paren = call_expr.find("(")
        close_paren = call_expr.rfind(")")
        arg_text = call_expr[open_paren + 1:close_paren]

        try:
            expr_ast = ast.parse(call_expr, mode="eval")
        except SyntaxError:
            return raw
        if not isinstance(expr_ast.body, ast.Call) or not isinstance(expr_ast.body.func, ast.Name):
            return raw

        fn_name = expr_ast.body.func.id

        if fn_name == "call" and "-cmd" in mods:
            prefix_match = re.search(r"\(\s*(['\"].*?['\"])\s*\)\s*-cmd", mods)
            if prefix_match:
                return f"call_cmd({arg_text}, prefix={prefix_match.group(1)})"
            return f"call_cmd({arg_text})"

        if fn_name == "save" and "-overwrite" in mods:
            return call_expr.replace("save(", "save_overwrite(", 1)

        if fn_name == "update":
            if "-name" in mods:
                return f"update({arg_text}, mode='name')"
            if "-profile" in mods:
                return f"update({arg_text}, mode='profile')"

        return call_expr

    def _compute_has_args(
        self,
        *,
        text: str,
        pattern: str,
        is_cmd: bool,
        default_prefix: str,
        cmd_prefix_override: Optional[str],
    ) -> bool:
        message = (text or "").strip()
        if not message:
            return False

        if is_cmd:
            prefix = cmd_prefix_override if cmd_prefix_override is not None else default_prefix
            trigger = f"{prefix}{pattern}".strip()
            lowered_message = message.lower()
            lowered_trigger = trigger.lower()

            if lowered_message == lowered_trigger:
                return False
            if lowered_message.startswith(lowered_trigger):
                return bool(message[len(trigger):].strip())
            return False

        if pattern.startswith("r/") and pattern.endswith("/") and len(pattern) > 3:
            try:
                match = re.search(pattern[2:-1], message, flags=re.IGNORECASE)
            except re.error:
                return False
            if not match:
                return False
            remainder = (message[:match.start()] + " " + message[match.end():]).strip()
            return bool(remainder)

        lowered_message = message.lower()
        lowered_pattern = pattern.lower()
        idx = lowered_message.find(lowered_pattern)
        if idx < 0:
            return False

        remainder = (message[:idx] + " " + message[idx + len(pattern):]).strip()
        return bool(remainder)

    def _compute_command_args(
        self,
        *,
        text: str,
        pattern: str,
        is_cmd: bool,
        default_prefix: str,
        cmd_prefix_override: Optional[str],
    ) -> str:
        message = (text or "").strip()
        if not message:
            return ""

        if is_cmd:
            prefix = cmd_prefix_override if cmd_prefix_override is not None else default_prefix
            trigger = f"{prefix}{pattern}".strip()
            lowered_message = message.lower()
            lowered_trigger = trigger.lower()

            if lowered_message == lowered_trigger:
                return ""
            if lowered_message.startswith(lowered_trigger):
                return message[len(trigger):].strip()
            return ""

        if pattern.startswith("r/") and pattern.endswith("/") and len(pattern) > 3:
            try:
                match = re.search(pattern[2:-1], message, flags=re.IGNORECASE)
            except re.error:
                return ""
            if not match:
                return ""
            return (message[:match.start()] + " " + message[match.end():]).strip()

        lowered_message = message.lower()
        lowered_pattern = pattern.lower()
        idx = lowered_message.find(lowered_pattern)
        if idx < 0:
            return ""

        return (message[:idx] + " " + message[idx + len(pattern):]).strip()

    def _build_cga_builtins(self, *, trusted: bool, addon_name: str) -> Dict[str, Any]:
        builtins_map = dict(vars(py_builtins))
        if trusted:
            return builtins_map

        blocked_calls = {
            "breakpoint",
            "compile",
            "eval",
            "exec",
            "help",
            "input",
            "open",
        }
        for name in blocked_calls:
            if name in builtins_map:
                builtins_map[name] = self._blocked_cga_callable(name=name, addon_name=addon_name)

        allowed_import = builtins_map.get("__import__")

        def _guarded_import(name: str, globals_arg=None, locals_arg=None, fromlist=(), level: int = 0):
            root = str(name or "").split(".", 1)[0].lower()
            if root in self._UNTRUSTED_CGA_BLOCKED_IMPORTS:
                raise AddonRuntimeError(f"Addon '{addon_name}' is not trusted to import module '{root}'")
            if not callable(allowed_import):
                raise AddonRuntimeError("Python import system is unavailable")
            return allowed_import(name, globals_arg, locals_arg, fromlist, level)

        builtins_map["__import__"] = _guarded_import
        return builtins_map

    def _blocked_cga_callable(self, *, name: str, addon_name: str) -> Callable[..., Any]:
        def _blocked(*_args: Any, **_kwargs: Any) -> Any:
            raise AddonRuntimeError(f"Addon '{addon_name}' is not trusted to call built-in '{name}(...)'")

        return _blocked

    def _freeze_cga_data(self, value: Any) -> Any:
        if isinstance(value, dict):
            return MappingProxyType({k: self._freeze_cga_data(v) for k, v in value.items()})
        if isinstance(value, list):
            return tuple(self._freeze_cga_data(item) for item in value)
        if isinstance(value, tuple):
            return tuple(self._freeze_cga_data(item) for item in value)
        if isinstance(value, set):
            return frozenset(self._freeze_cga_data(item) for item in value)
        return value

    def _build_cga_context_view(self, ctx: AddonContext) -> CGAContextView:
        raw_data: Dict[str, Any] = ctx.data if isinstance(ctx.data, dict) else {}
        return CGAContextView(
            text=str(ctx.text or ""),
            sender=str(ctx.sender or ""),
            user_id=str(ctx.user_id or ""),
            data=self._freeze_cga_data(raw_data),
            command_prefix=str(ctx.command_prefix or ""),
            addon_name=str(ctx.addon_name or ""),
            is_admin=bool(ctx.is_admin),
            trusted=bool(ctx.trusted),
        )

    def _build_context(
        self,
        addon: _AddonDefinition,
        *,
        text: str,
        sender: str,
        user_id: str,
        data: Dict[str, Any],
    ) -> AddonContext:
        effective_prefix = addon.command_prefix or self.command_prefix
        isolated_data = deepcopy(data) if isinstance(data, dict) else {}
        return AddonContext(
            text=text,
            sender=sender,
            user_id=str(user_id),
            data=isolated_data,
            command_prefix=effective_prefix,
            addon_name=addon.name,
            is_admin=str(user_id) in self.admin_ids,
            trusted=addon.trusted,
            _send_reply=self._send_reply,
            _dispatch_call=self._dispatch_call,
            _save_content=self._save_content,
            _update_profile=self._update_profile,
            _push_raw=self._push_raw,
            _role_checker=self._role_checker,
            _pull_raw=self._pull_raw,
            _addon_dir=addon.path.parent,
        )

    def _rule_inhibitor(self, addon: _AddonDefinition, rule: _Rule) -> Optional[str]:
        """Return the name of the addon inhibiting this rule, if any."""
        keys = [rule.pattern.lower()]
        if addon.prefix:
            keys.append(f"{addon.prefix}_{rule.pattern}".lower())
        for key in keys:
            inhibitor = self._inhibited_registry.get(key)
            if inhibitor:
                return inhibitor
        return None

    def _dispatch_call(self, caller_ctx: AddonContext, command_text: str) -> None:
        """Resolve call(...) from within an addon: cross-addon dispatch first, then bot commands."""
        raw_key = command_text.strip().lower()

        # call_cmd(...) always prepends a chat prefix, but cross-addon registry keys are unprefixed;
        # try both forms so "tgt_greet" resolves whether or not a prefix was added.
        candidate_keys = [raw_key]
        for candidate_prefix in {caller_ctx.command_prefix, self.command_prefix}:
            if candidate_prefix and raw_key.startswith(candidate_prefix.lower()):
                candidate_keys.append(raw_key[len(candidate_prefix):])

        target = None
        for key in candidate_keys:
            target = self._command_registry.get(key)
            if target is not None:
                break

        if target is not None:
            addon, rule = target
            inhibitor = self._rule_inhibitor(addon, rule)
            if inhibitor:
                self._send_reply(f"Error: Command inhibited by {inhibitor}", None)
                return

            ctx = self._build_context(
                addon,
                text=command_text,
                sender=caller_ctx.sender,
                user_id=caller_ctx.user_id,
                data=caller_ctx.data,
            )
            try:
                rule.handler(ctx)
            except Exception as exc:
                self._send_reply(f"Addon '{addon.name}' error: {type(exc).__name__}: {exc}", None)
            return

        # Not a cross-addon command; fall back to dispatching as a normal bot command
        bare_key = raw_key
        for candidate_prefix in {caller_ctx.command_prefix, self.command_prefix}:
            if candidate_prefix and bare_key.startswith(candidate_prefix.lower()):
                bare_key = bare_key[len(candidate_prefix):]
                break
        inhibitor = self._inhibited_registry.get(bare_key)
        if inhibitor:
            self._send_reply(f"Error: Command inhibited by {inhibitor}", None)
            return
        self._execute_command(command_text)


    def notify_reply(self, text: str) -> None:
        """Dispatch successful bot replies without turning them into user commands."""
        if getattr(self._reply_runtime, "active", False):
            return
        with self._state_lock:
            if self.is_in_maintenance():
                return
            self._reply_runtime.active = True
            try:
                for addon in self._addons:
                    for rule in addon.reply_rules:
                        if not rule.matches(text, addon.command_prefix or self.command_prefix):
                            continue
                        ctx = self._build_context(
                            addon, text=text, sender="Bot", user_id="",
                            data={"sender_type": "bot"},
                        )
                        try:
                            rule.handler(ctx)
                        except Exception:
                            logging.getLogger(__name__).exception(
                                "Addon '%s' reply listener failed", addon.name,
                            )
            finally:
                self._reply_runtime.active = False

    def handle_message(self, *, text: str, sender: str, user_id: str, data: Dict[str, Any]) -> bool:
        if self.is_in_maintenance():
            return False

        pending_wait = self._pending_waits.pop(str(user_id), None)
        if pending_wait is not None:
            wait_addon, wait_handler = pending_wait
            wait_ctx = self._build_context(wait_addon, text=text, sender=sender, user_id=user_id, data=data)
            try:
                wait_result = wait_handler(wait_ctx)
                if wait_result is not False:
                    return True
            except Exception as exc:
                self._send_reply(f"Addon '{wait_addon.name}' wait error: {type(exc).__name__}: {exc}", None)
                return True

        for addon in self._addons:
            effective_prefix = addon.command_prefix or self.command_prefix
            for rule in addon.rules:
                if not rule.matches(text, effective_prefix):
                    continue

                inhibitor = self._rule_inhibitor(addon, rule)
                if inhibitor:
                    self._send_reply(f"Error: Command inhibited by {inhibitor}", None)
                    return True

                ctx = self._build_context(addon, text=text, sender=sender, user_id=user_id, data=data)

                try:
                    result = rule.handler(ctx)
                    # Python addons can return False to explicitly opt out and
                    # let subsequent rules/core handlers continue processing.
                    if result is False:
                        continue
                except Exception as exc:
                    self._send_reply(f"Addon '{addon.name}' error: {type(exc).__name__}: {exc}", None)
                return True

        return False

    def get_addon_help_categories(self) -> Dict[str, Dict[str, Any]]:
        """
        Return addon-declared help categories shaped exactly like the bot's
        built-in HELP_CATEGORIES dict: {category_key: {"description", "commands"}}.
        """
        categories: Dict[str, Dict[str, Any]] = {}
        for addon in self._addons:
            if not addon.help_category or not addon.help_commands:
                continue
            key = addon.help_category.strip().lower()
            if not key:
                continue
            categories[key] = {
                "description": addon.name,
                "commands": dict(addon.help_commands),
            }
        return categories

    def get_status(self) -> List[AddonStatus]:
        statuses: List[AddonStatus] = []
        for addon in self._addons:
            statuses.append(
                AddonStatus(
                    name=addon.name,
                    path=str(addon.path),
                    loaded=True,
                    rule_count=len(addon.rules) + len(addon.reply_rules),
                    trusted=addon.trusted,
                )
            )

        for filename, error in self._errors.items():
            statuses.append(
                AddonStatus(
                    name=filename,
                    path=str(self.addons_dir / filename),
                    loaded=False,
                    rule_count=0,
                    trusted=False,
                    error=error,
                )
            )

        return statuses

    def format_status_text(self) -> str:
        statuses = self.get_status()
        if not statuses:
            return "No addons found in addons/."

        lines = ["Addon Status:"]
        for status in statuses:
            if status.loaded:
                trust = "trusted" if status.trusted else "untrusted"
                lines.append(f"- {status.name}: loaded ({status.rule_count} rule(s), {trust})")
            else:
                lines.append(f"- {status.name}: failed ({status.error})")
        return "\n".join(lines)
