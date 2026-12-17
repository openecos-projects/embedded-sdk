"""Read-only selection information for a global SDK update."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from .sdk_pin import find_project_pin
from .sdk_registry import SdkRegistry
from .sdk_resolver import SdkResolver


def project_impact(
    registry: SdkRegistry, project: Optional[Path], new_default: Optional[str],
) -> Optional[dict[str, Any]]:
    """Report selection, not build compatibility. Never change or repair a pin."""
    path = project or Path.cwd()
    try:
        root = path.expanduser().resolve()
        if not root.is_dir():
            return {"state": "unavailable", "reason": f"not a directory: {root}"}
        pin = find_project_pin(root)
        if not pin and not any(
            (directory / ".ecos/project.yml").is_file() for directory in (root, *root.parents)
        ):
            if project is None:
                return None
            return {"state": "unavailable", "reason": f"no ECOS project or pin at {root}"}
        current = SdkResolver(
            registry, checkout_hint=Path(__file__).resolve().parents[4],
        ).resolve(project=root)
    except (OSError, ValueError, RuntimeError) as exc:
        # A broken project must not prevent checking the global feed.
        return {"state": "unavailable", "reason": str(exc)}
    follows_default = current.source in ("active-registration", "checkout-entry")
    return {
        "state": "selected",
        "source": current.source,
        "pinned": pin is not None,
        "version": current.version,
        "version_after": new_default if follows_default and new_default else current.version,
    }
