"""ClankerGuy addon toolkit."""

from .manager import AddonContext, AddonManager, AddonRuntimeError, AddonStatus
from .updates import (
    AddonUpdateChecker,
    UpdateReport,
    build_manifest,
    check_for_addon_updates,
    compute_addon_digests,
)

__all__ = [
    "AddonContext",
    "AddonManager",
    "AddonRuntimeError",
    "AddonStatus",
    "AddonUpdateChecker",
    "UpdateReport",
    "build_manifest",
    "check_for_addon_updates",
    "compute_addon_digests",
]
