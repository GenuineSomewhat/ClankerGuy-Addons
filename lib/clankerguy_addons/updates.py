"""Addon update detection against the ClankerGuy-Addons mirror repo.

The mirror repo publishes a ``manifest.json`` (built by its
``generate_manifest.py``) containing a content digest per addon. The bot
computes the same digests for its local ``addons/`` directory and compares
the two to detect addons that are outdated, missing, or local-only.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

MANIFEST_VERSION = 1
DEFAULT_MANIFEST_URL = (
    "https://raw.githubusercontent.com/GenuineSomewhat/ClankerGuy-Addons/main/manifest.json"
)

_IGNORED_DIR_NAMES = {"__pycache__", ".git"}
_IGNORED_SUFFIXES = {".pyc", ".pyo"}
_LOOSE_ADDON_SUFFIXES = {".py", ".cga"}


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


def build_manifest(addons_dir: str | Path) -> Dict[str, Any]:
    """Build the manifest payload the mirror repo publishes as manifest.json."""
    return {
        "manifest_version": MANIFEST_VERSION,
        "addons": {name: {"digest": digest} for name, digest in compute_addon_digests(addons_dir).items()},
    }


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
    """Checks the mirror repo's manifest for addon updates."""

    def __init__(self, addons_dir: str | Path, manifest_url: str = DEFAULT_MANIFEST_URL) -> None:
        self.addons_dir = Path(addons_dir)
        self.manifest_url = manifest_url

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


def check_for_addon_updates(
    addons_dir: str | Path,
    manifest_url: Optional[str] = None,
    timeout: float = 10.0,
) -> UpdateReport:
    """Convenience wrapper: compare ``addons_dir`` against the mirror manifest."""
    checker = AddonUpdateChecker(addons_dir, manifest_url or DEFAULT_MANIFEST_URL)
    return checker.check(timeout=timeout)
