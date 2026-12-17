"""Read-only details shared by SDK listing and the locked uninstall check."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .host_cli import InstallerError
from .project_index import inspect_projects
from .sdk_payload import INSTALL_MARKER, _inventory_digest, measure_tree
from .sdk_registry import SdkRegistrationNotFound, SdkRegistry


def verify_release(state: dict[str, Any], name: str) -> dict[str, Any]:
    """Verify a managed release before reporting its size or allowing removal."""
    entry = state["sdks"].get(name)
    if entry is None:
        raise SdkRegistrationNotFound(f"SDK registration does not exist: {name}")
    if entry["kind"] != "release" or entry["channel"] != "release":
        raise InstallerError(f"SDK registration {name!r} is not a release installation")
    root = Path(entry["root"]).expanduser()
    if (root.is_symlink() or not root.is_dir() or root.resolve() != root
            or root.name != entry["sdk_version"] or (root / INSTALL_MARKER).is_symlink()):
        raise InstallerError(f"SDK release path is missing or unsafe: {root}")
    for other_name, other_entry in state["sdks"].items():
        if other_name != name and Path(other_entry["root"]).expanduser().resolve() == root:
            raise InstallerError(
                f"SDK release {root} is also registered as {other_name!r}"
            )
    try:
        marker_path = root / INSTALL_MARKER
        if not marker_path.is_file():
            raise InstallerError(f"SDK release has no valid installation marker: {root}")
        raw = marker_path.read_bytes()
        marker = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise InstallerError(f"SDK release has no valid installation marker: {root}") from exc
    changed = f"SDK release content has changed; refusing to uninstall: {root}"
    if (
        not isinstance(marker, dict)
        or marker.get("sdk_id") != entry["sdk_id"]
        or marker.get("sdk_version") != entry["sdk_version"]
        or not isinstance(marker.get("files"), dict)
    ):
        raise InstallerError(changed)
    try:
        files, size = measure_tree(root)
    except OSError as exc:
        raise InstallerError(f"cannot inspect SDK release {root}: {exc}") from exc
    digest = _inventory_digest(files)
    if (
        marker.get("digest") != digest
        or marker.get("files") != files
        or (entry.get("digest") is not None and entry["digest"] != digest)
    ):
        raise InstallerError(changed)
    return {
        "root": str(root),
        "digest": digest,
        "files": len(files),
        "size_bytes": size + len(raw),
    }


def uninstall_constraints(
    active: bool, references: tuple[list[str], list[str], list[str]], *,
    allow_pinned: bool = False,
) -> dict[str, Any]:
    pinned, rollback, unknown = references
    blockers = []
    if active:
        blockers.append("This SDK is active. Run 'ecos sdk use NAME' to switch first.")
    if not allow_pinned:
        for reason, paths in (
            ("Pinned projects", pinned), ("Project rollback requires this SDK", rollback),
            ("Cannot verify projects", unknown),
        ):
            if paths:
                blockers.append(
                    f"{reason}: {', '.join(paths)}. Review these projects before "
                    "using --allow-pinned."
                )
    return {
        "blocked": bool(blockers),
        "blockers": blockers,
        "pinned_projects": pinned,
        "rollback_projects": rollback,
        "unverified_projects": unknown,
    }


def inspect_versions(
    registry: SdkRegistry, *, projects: Sequence[Path] = (),
) -> dict[str, Any]:
    """Summarize the same known references used by a default uninstall preview."""
    state = registry.load()
    data = registry.inspect_registry(state)
    selections = inspect_projects(registry, projects)
    for entry in data["entries"]:
        name = entry["name"]
        entry.update(uninstall_constraints(entry["active"], selections.matching(name, entry)))
        entry["size_bytes"] = None
        if entry["error"]:
            entry["blockers"].append(entry["error"])
        else:
            try:
                entry["size_bytes"] = verify_release(state, name)["size_bytes"]
            except (InstallerError, OSError, ValueError, RuntimeError) as exc:
                # A checkout, moved registration or modified package must never
                # hide the status of the remaining installations.
                entry["blockers"].append(str(exc))
        entry["blocked"] = bool(entry["blockers"])
    return data
