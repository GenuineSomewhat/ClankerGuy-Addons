"""Addon update detection against the ClankerGuy-Addons mirror repo.

The mirror repo publishes a ``manifest.json`` (built by its
``generate_manifest.py``) containing a content digest per addon. The bot
computes the same digests for its local ``addons/`` directory and compares
the two to detect addons that are outdated, missing, or local-only.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

MANIFEST_VERSION = 1
DEFAULT_RAW_BASE_URL = (
    "https://raw.githubusercontent.com/GenuineSomewhat/ClankerGuy-Addons/main"
)
DEFAULT_MANIFEST_URL = f"{DEFAULT_RAW_BASE_URL}/manifest.json"

_IGNORED_DIR_NAMES = {"__pycache__", ".git"}
_IGNORED_SUFFIXES = {".pyc", ".pyo"}
_LOOSE_ADDON_SUFFIXES = {".py", ".cga"}
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]*$")


def _iter_bundle_files(bundle_dir: Path) -> List[Path]:
    """Return the files inside an addon bundle that count toward its digest."""
    files: List[Path] = []
    for path in sorted(bundle_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix in _IGNORED_SUFFIXES:
            continue
        relative = path.relative_to(bundle_dir)
        if any(part in _IGNORED_DIR_NAMES or part.startswith(".") for part in relative.parts):
            continue
        files.append(path)
    return files


def _digest_files(base_dir: Path, files: List[Path]) -> str:
    """Hash relative paths + contents so renames and edits both change the digest."""
    digest = hashlib.sha256()
    for path in files:
        relative = path.relative_to(base_dir).as_posix()
        data = path.read_bytes()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(len(data)).encode("ascii"))
        digest.update(b"\x00")
        digest.update(data)
    return digest.hexdigest()


def compute_addon_digests(addons_dir: str | Path) -> Dict[str, str]:
    """Compute a deterministic digest per addon in ``addons_dir``.

    Addon units mirror AddonManager discovery: directories are bundles
    (e.g. ``eightball.addon``) and top-level ``*.py``/``*.cga`` files are
    loose addons. Docs and caches are ignored.
    """
    root = Path(addons_dir)
    digests: Dict[str, str] = {}
    if not root.is_dir():
        return digests

    for entry in sorted(root.iterdir()):
        if entry.name.startswith(".") or entry.name.startswith("__"):
            continue
        if entry.is_dir():
            files = _iter_bundle_files(entry)
            if files:
                digests[entry.name] = _digest_files(entry, files)
        elif entry.suffix in _LOOSE_ADDON_SUFFIXES and not entry.name.endswith(".py.example"):
            digests[entry.name] = _digest_files(root, [entry])
    return digests


def _manifest_entry(addons_dir: Path, name: str) -> Optional[Dict[str, Any]]:
    """Build the manifest entry (digest + per-file hashes) for one addon."""
    entry_path = addons_dir / name
    if entry_path.is_dir():
        files = _iter_bundle_files(entry_path)
        if not files:
            return None
        base, kind = entry_path, "bundle"
    elif entry_path.is_file():
        files, base, kind = [entry_path], addons_dir, "file"
    else:
        return None

    file_entries = []
    for path in files:
        data = path.read_bytes()
        file_entries.append(
            {
                "path": path.relative_to(base).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
            }
        )
    return {"type": kind, "digest": _digest_files(base, files), "files": file_entries}


def build_manifest(addons_dir: str | Path) -> Dict[str, Any]:
    """Build the manifest payload the mirror repo publishes as manifest.json."""
    root = Path(addons_dir)
    addons: Dict[str, Any] = {}
    for name in compute_addon_digests(root):
        entry = _manifest_entry(root, name)
        if entry is not None:
            addons[name] = entry
    return {"manifest_version": MANIFEST_VERSION, "addons": addons}


def resolve_addon_name(name: str, available: Any) -> Optional[str]:
    """Match ``name`` against known addon names, case-insensitively.

    Accepts the exact name, or the name without its ``.addon``/file suffix
    (e.g. ``eightball`` -> ``eightball.addon`` or ``eightball.cga``).
    """
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    candidates = list(available)
    for candidate in candidates:
        if candidate.lower() == wanted:
            return candidate
    for candidate in candidates:
        stem = candidate.lower()
        for suffix in (".addon", ".cga", ".py"):
            if stem.endswith(suffix) and stem[: -len(suffix)] == wanted:
                return candidate
    return None


@dataclass
class UpdateReport:
    """Result of comparing local addons against the mirror manifest."""

    updated: List[str] = field(default_factory=list)      # remote digest differs from local
    new_remote: List[str] = field(default_factory=list)   # on the mirror, not installed locally
    local_only: List[str] = field(default_factory=list)   # installed locally, not on the mirror
    up_to_date: List[str] = field(default_factory=list)

    @property
    def has_updates(self) -> bool:
        return bool(self.updated or self.new_remote)

    def summary(self) -> str:
        if not self.has_updates:
            return "All addons are up to date with the mirror."
        parts: List[str] = []
        if self.updated:
            parts.append("Updates available: " + ", ".join(self.updated))
        if self.new_remote:
            parts.append("New on mirror: " + ", ".join(self.new_remote))
        if self.local_only:
            parts.append("Local-only: " + ", ".join(self.local_only))
        return " | ".join(parts)


def compare_manifests(local: Dict[str, str], remote: Dict[str, str]) -> UpdateReport:
    report = UpdateReport()
    for name in sorted(set(local) | set(remote)):
        if name not in remote:
            report.local_only.append(name)
        elif name not in local:
            report.new_remote.append(name)
        elif local[name] != remote[name]:
            report.updated.append(name)
        else:
            report.up_to_date.append(name)
    return report


class AddonUpdateChecker:
    """Checks the mirror repo's manifest for addon updates and installs them."""

    def __init__(
        self,
        addons_dir: str | Path,
        manifest_url: str = DEFAULT_MANIFEST_URL,
        raw_base_url: str = DEFAULT_RAW_BASE_URL,
    ) -> None:
        self.addons_dir = Path(addons_dir)
        self.manifest_url = manifest_url
        self.raw_base_url = raw_base_url.rstrip("/")

    def fetch_remote_manifest(self, timeout: float = 10.0) -> Dict[str, Any]:
        import requests

        response = requests.get(self.manifest_url, timeout=timeout)
        response.raise_for_status()
        manifest = response.json()
        if not isinstance(manifest, dict) or "addons" not in manifest:
            raise ValueError(f"Invalid addon manifest at {self.manifest_url}")
        return manifest

    def check(self, timeout: float = 10.0) -> UpdateReport:
        """Fetch the mirror manifest and compare it with local addons."""
        manifest = self.fetch_remote_manifest(timeout=timeout)
        remote = {
            str(name): str((info or {}).get("digest") or "")
            for name, info in (manifest.get("addons") or {}).items()
        }
        local = compute_addon_digests(self.addons_dir)
        return compare_manifests(local, remote)

    # -- install / uninstall / info -------------------------------------

    def _validate_names(self, addon_name: str, rel_paths: List[str]) -> None:
        if not _SAFE_NAME_RE.match(addon_name):
            raise ValueError(f"Unsafe addon name '{addon_name}'")
        for rel in rel_paths:
            parts = Path(rel).parts
            if not parts or rel.startswith(("/", "\\")) or any(p in {"..", ""} for p in parts):
                raise ValueError(f"Unsafe file path '{rel}' in manifest entry for '{addon_name}'")

    def _fetch_file(self, url: str, timeout: float) -> bytes:
        import requests

        response = requests.get(url, timeout=timeout)
        response.raise_for_status()
        return response.content

    def install(self, name: str, timeout: float = 30.0) -> str:
        """Download an addon from the mirror and install/replace it locally.

        Returns the resolved addon name. Every file is verified against the
        manifest's sha256 before anything existing is replaced.
        """
        manifest = self.fetch_remote_manifest(timeout=timeout)
        addons = manifest.get("addons") or {}
        resolved = resolve_addon_name(name, addons)
        if not resolved:
            raise ValueError(f"Addon '{name}' was not found on the mirror")

        entry = addons[resolved] or {}
        files = entry.get("files") or []
        if not files:
            raise ValueError(
                f"Mirror manifest has no file list for '{resolved}' (regenerate manifest.json)"
            )
        kind = entry.get("type") or "bundle"
        rel_paths = [str(f.get("path") or "") for f in files]
        self._validate_names(resolved, rel_paths)

        downloaded: List[tuple[str, bytes]] = []
        for file_info in files:
            rel = str(file_info["path"])
            if kind == "bundle":
                url = f"{self.raw_base_url}/addons/{resolved}/{rel}"
            else:
                url = f"{self.raw_base_url}/addons/{rel}"
            data = self._fetch_file(url, timeout)
            expected = str(file_info.get("sha256") or "")
            actual = hashlib.sha256(data).hexdigest()
            if expected and actual != expected:
                raise ValueError(f"Checksum mismatch for '{resolved}/{rel}' (download corrupted?)")
            downloaded.append((rel, data))

        self.addons_dir.mkdir(parents=True, exist_ok=True)
        target = self.addons_dir / resolved
        if kind == "bundle":
            staging = Path(tempfile.mkdtemp(prefix=f".{resolved}.", dir=self.addons_dir))
            try:
                for rel, data in downloaded:
                    dest = staging / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                if target.exists():
                    shutil.rmtree(target)
                staging.rename(target)
            except Exception:
                shutil.rmtree(staging, ignore_errors=True)
                raise
        else:
            tmp = target.with_name(target.name + ".tmp-download")
            tmp.write_bytes(downloaded[0][1])
            tmp.replace(target)
        return resolved

    def uninstall(self, name: str) -> str:
        """Remove a locally installed addon (bundle dir or loose file)."""
        local = compute_addon_digests(self.addons_dir)
        resolved = resolve_addon_name(name, local)
        if not resolved:
            raise ValueError(f"Addon '{name}' is not installed")
        self._validate_names(resolved, [])
        target = (self.addons_dir / resolved).resolve()
        if self.addons_dir.resolve() not in target.parents:
            raise ValueError(f"Refusing to remove '{resolved}': outside the addons directory")
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return resolved

    def info(self, name: str, timeout: float = 10.0) -> Dict[str, Any]:
        """Describe one addon: install state and how it compares to the mirror."""
        remote_addons: Dict[str, Any] = {}
        remote_error: Optional[str] = None
        try:
            remote_addons = self.fetch_remote_manifest(timeout=timeout).get("addons") or {}
        except Exception as exc:
            remote_error = str(exc)

        local = compute_addon_digests(self.addons_dir)
        resolved = resolve_addon_name(name, local) or resolve_addon_name(name, remote_addons)
        if not resolved:
            raise ValueError(f"Addon '{name}' was not found locally or on the mirror")

        local_digest = local.get(resolved)
        remote_entry = remote_addons.get(resolved) or {}
        remote_digest = remote_entry.get("digest")

        if local_digest and remote_digest:
            status = "up to date" if local_digest == remote_digest else "update available"
        elif local_digest:
            status = "local only (not on mirror)" if not remote_error else "installed (mirror unreachable)"
        else:
            status = "not installed (available on mirror)"

        remote_files = remote_entry.get("files") or []
        return {
            "name": resolved,
            "installed": local_digest is not None,
            "status": status,
            "local_digest": local_digest,
            "remote_digest": remote_digest,
            "remote_file_count": len(remote_files) or None,
            "remote_size": sum(int(f.get("size") or 0) for f in remote_files) or None,
            "remote_error": remote_error,
        }


def check_for_addon_updates(
    addons_dir: str | Path,
    manifest_url: Optional[str] = None,
    timeout: float = 10.0,
) -> UpdateReport:
    """Convenience wrapper: compare ``addons_dir`` against the mirror manifest."""
    checker = AddonUpdateChecker(addons_dir, manifest_url or DEFAULT_MANIFEST_URL)
    return checker.check(timeout=timeout)
