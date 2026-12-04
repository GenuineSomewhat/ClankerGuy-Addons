#!/usr/bin/env python3
"""Regenerate manifest.json for the addon mirror.

Run this after changing anything under addons/ and commit the result.
Bots fetch manifest.json to detect which addons have updates available.

Usage: python generate_manifest.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

from lib.clankerguy_addons.updates import build_manifest  # noqa: E402


def main() -> int:
    addons_dir = REPO_ROOT / "addons"
    manifest = build_manifest(addons_dir)
    output = REPO_ROOT / "manifest.json"
    output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {output} with {len(manifest['addons'])} addon(s):")
    for name in manifest["addons"]:
        print(f"  - {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
