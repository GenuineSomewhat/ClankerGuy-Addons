"""Root-level addon integration for ClankerGuy bot instances."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
import json
import os
import re
import subprocess
import sys

from .clankerguy_addons import AddonManager


def _package_name(requirement: str) -> str:
    """Normalize a requirement line down to its bare package name for de-duplication."""
    return re.split(r"[<>=!~\[; ]", requirement.strip(), maxsplit=1)[0].strip().lower()


def _read_requirements_lines(path: Path) -> List[str]:
    if not path.exists():
        return []
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(stripped)
    return lines


def sync_addon_requirements(bot_root: str) -> bool:
    """
    Reset requirements.txt to requirements_base.txt, then append every addon's
    own requirements.txt (deduped by package name). Returns True if the
    resulting requirements.txt content changed.

    No-op (returns False) if requirements_base.txt does not exist, so bots that
    don't opt into this convention are left untouched.
    """
    root = Path(bot_root)
    base_file = root / "requirements_base.txt"
    if not base_file.exists():
        return False

    base_lines = _read_requirements_lines(base_file)
    seen = {_package_name(r) for r in base_lines}
    combined = list(base_lines)

    addons_dir = root / "addons"
    if addons_dir.exists():
        for addon_req_file in sorted(addons_dir.glob("*/requirements.txt")):
            for requirement in _read_requirements_lines(addon_req_file):
                name = _package_name(requirement)
                if name and name not in seen:
                    seen.add(name)
                    combined.append(requirement)

    new_content = ("\n".join(combined) + "\n") if combined else ""
    main_file = root / "requirements.txt"
    old_content = main_file.read_text(encoding="utf-8") if main_file.exists() else None

    if old_content == new_content:
        return False

    main_file.write_text(new_content, encoding="utf-8")
    return True


def install_requirements(bot_root: str) -> Tuple[bool, str]:
    """Run pip install -r requirements.txt inside the current interpreter's environment."""
    requirements_file = Path(bot_root) / "requirements.txt"
    if not requirements_file.exists():
        return True, "No requirements.txt to install."
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(requirements_file)],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if result.returncode == 0:
            return True, "Requirements installed successfully."
        return False, (result.stderr or result.stdout or "pip install failed")[:500]
    except Exception as e:
        return False, str(e)


def ensure_addon_requirements(
    bot_root: str,
    send_reply: Callable[[str, Optional[str]], None],
    restart_bot: Callable[[], None],
) -> bool:
    """
    Rebuild requirements.txt from requirements_base.txt + every addon's own
    requirements.txt. If anything changed, install the new requirements and
    restart the bot so they load cleanly.

    Returns True if a restart was triggered (the caller should stop; the
    process is expected to exit shortly after restart_bot() is called).
    """
    if not sync_addon_requirements(bot_root):
        return False

    send_reply("Addon requirements changed. Installing dependencies...", None)
    success, message = install_requirements(bot_root)
    if not success:
        send_reply(f"\u274c Failed to install addon requirements: {message}", None)
        return False

    send_reply("Dependencies installed. Restarting bot to load them properly...", None)
    restart_bot()
    return True


def _parse_simple_yaml_map(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not path.exists():
        return values

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def _shape_role_mapping(raw_mapping: Dict[str, List[str]]) -> Dict[str, Set[str]]:
    role_to_users: Dict[str, Set[str]] = {}

    # If every key looks numeric, treat as user -> roles.
    numeric_keys = [k for k in raw_mapping.keys() if str(k).isdigit()]
    if raw_mapping and len(numeric_keys) == len(raw_mapping):
        for user_id, roles in raw_mapping.items():
            for role in roles:
                role_to_users.setdefault(str(role), set()).add(str(user_id))
        return role_to_users

    for role, users in raw_mapping.items():
        role_to_users.setdefault(str(role), set()).update(str(u) for u in users)
    return role_to_users


def _parse_roles_json(path: Path) -> Dict[str, Set[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    raw_mapping = {str(k): [str(v) for v in vs] for k, vs in data.items() if isinstance(vs, list)}
    return _shape_role_mapping(raw_mapping)


def _parse_roles_yaml(path: Path) -> Dict[str, Set[str]]:
    """
    Parse a small subset of YAML role files.

    Supported layouts:
    1) role -> list of user_ids
    2) user_id -> list of role names
    """
    if not path.exists():
        return {}

    lines = path.read_text(encoding="utf-8").splitlines()
    raw_mapping: Dict[str, List[str]] = {}
    current_key: Optional[str] = None

    for raw in lines:
        stripped = raw.split("#", 1)[0].rstrip()
        if not stripped.strip():
            continue

        if not raw.startswith(" ") and ":" in stripped:
            key = stripped.split(":", 1)[0].strip().strip("\"'")
            current_key = key
            raw_mapping.setdefault(current_key, [])
            continue

        if current_key is None:
            continue

        item = stripped.strip()
        if item.startswith("-"):
            value = item[1:].strip().strip(",").strip().strip("\"'")
            if value:
                raw_mapping[current_key].append(value)

    return _shape_role_mapping(raw_mapping)


def _parse_roles_file(path: Path) -> Dict[str, Set[str]]:
    """Parse a role file, preferring JSON (dict[str, list[str]]) with a tolerant YAML fallback."""
    if not path.exists():
        return {}
    if path.suffix.lower() == ".json":
        return _parse_roles_json(path)
    return _parse_roles_yaml(path)


def _resolve_roles_file(directory: Path) -> Optional[Path]:
    for candidate in ("roles.json", "roles.yaml"):
        path = directory / candidate
        if path.exists():
            return path
    return None


@dataclass
class BotAddonHandler:
    manager: AddonManager
    command_prefix: str
    admin_ids: Set[str]
    dev_ids: Set[str]
    bot_root: str
    restart_bot: Callable[[], None]

    def handle_addon_admin_command(self, text: str, sender: str, user_id: str, send_reply: Callable[[str], None]) -> bool:
        normalized = (text or "").strip().lower()
        if not normalized.startswith(f"{self.command_prefix}addons"):
            return False

        parts = normalized.split()
        subcommand = parts[1] if len(parts) >= 2 else "status"

        if subcommand in {"reload", "load"} and str(user_id) not in self.dev_ids and str(user_id) not in self.admin_ids:
            send_reply(f"{sender}: Only admins/devs can reload addons.")
            return True

        if subcommand in {"reload", "load"}:
            restarted = ensure_addon_requirements(
                self.bot_root,
                lambda msg, image_url=None: send_reply(msg),
                self.restart_bot,
            )
            if restarted:
                return True  # process is exiting; nothing left to do

            self.manager.reload_all()
            send_reply("Addons reloaded.\n" + self.manager.format_status_text())
            return True

        if subcommand == "list":
            statuses = [s for s in self.manager.get_status() if s.loaded]
            if not statuses:
                send_reply("No loaded addons.")
                return True
            names = ", ".join(sorted(s.name for s in statuses))
            send_reply(f"Loaded addons: {names}")
            return True

        if subcommand == "status":
            send_reply(self.manager.format_status_text())
            return True

        send_reply(f"Unknown addon command '{subcommand}'. Try: {self.command_prefix}addons status|list|reload")
        return True

    def dispatch_message(self, text: str, sender: str, user_id: str, data: Dict[str, Any]) -> bool:
        return self.manager.handle_message(text=text, sender=sender, user_id=user_id, data=data)


def create_addon_handler(
    *,
    bot_root: str,
    admin_ids: Sequence[str],
    dev_ids: Sequence[str],
    send_reply: Callable[[str, Optional[str]], None],
    execute_command: Callable[[str], None],
    save_content: Callable[[str, str, Optional[int], bool], None],
    update_profile: Callable[[str, str], None],
    push_raw: Callable[[Dict[str, Any]], None],
    restart_bot: Callable[[], None],
    pull_raw: Optional[Callable[[str], Any]] = None,
) -> BotAddonHandler:
    root = Path(bot_root)
    command_prefix = "!"

    botinfo = _parse_simple_yaml_map(root / "botinfo.yaml")
    if botinfo.get("command_prefix"):
        command_prefix = botinfo["command_prefix"]

    ensure_addon_requirements(bot_root, send_reply, restart_bot)

    root_roles_file = _resolve_roles_file(root)
    global_roles = _parse_roles_file(root_roles_file) if root_roles_file else {}

    def _role_checker(user_id: str, role_name: str, addon_roles_file: Optional[str]) -> bool:
        wanted = (role_name or "").strip()
        if not wanted:
            return False

        uid = str(user_id)
        if uid in set(str(a) for a in admin_ids):
            return True

        if uid in global_roles.get(wanted, set()):
            return True

        if addon_roles_file:
            addon_roles = _parse_roles_file(Path(addon_roles_file))
            if uid in addon_roles.get(wanted, set()):
                return True

        return False

    manager = AddonManager(
        addons_dir=str(root / "addons"),
        command_prefix=command_prefix,
        admin_ids=admin_ids,
        send_reply=send_reply,
        execute_command=execute_command,
        save_content=save_content,
        update_profile=update_profile,
        push_raw=push_raw,
        role_checker=_role_checker,
        pull_raw=pull_raw or (lambda path: None),
    )
    manager.load_all()

    return BotAddonHandler(
        manager=manager,
        command_prefix=command_prefix,
        admin_ids=set(str(a) for a in admin_ids),
        dev_ids=set(str(d) for d in dev_ids),
        bot_root=bot_root,
        restart_bot=restart_bot,
    )
