"""Read-only migration impact based on the same project model as a build."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from . import project_model
from .project_metadata import parse_project_metadata
from .sdk_pin import PROJECT_PIN_RELATIVE_PATH, parse_project_pin
from .sdk_registry import SdkRegistry, registered_context


_Pair = tuple[str, Optional[str]]
_Model = dict[str, Any]


def _inspect(
    registry: SdkRegistry, root: Path, pair: _Pair,
) -> tuple[Optional[_Model], dict[str, str]]:
    """A missing SDK or stale pin cannot prevent metadata-only recovery."""
    project, pin = pair
    if pin is None:
        return None, {
            "state": "unverified",
            "reason": "No local SDK pin. Check SDK selection after restoring the project.",
        }

    path = root / PROJECT_PIN_RELATIVE_PATH
    try:
        identity = parse_project_pin(path, pin)
        name, entry = registry.find(identity["registration"], exact=True)
        context = registered_context(name, entry, source="migration preview")
        if (context.sdk_id, context.version) != (identity["sdk_id"], identity["sdk_version"]):
            return None, {"state": "unavailable", "reason": "SDK identity differs from its pin."}
        metadata = parse_project_metadata(path.with_name("project.yml"), project)
        model = project_model.resolve_project(context, project_root=root, metadata_override=metadata)
    except (RuntimeError, OSError, ValueError) as exc:
        return None, {"state": "unavailable", "reason": str(exc)}
    return model, {"state": "available"}


def _profile_values(model: _Model) -> dict[str, str]:
    profiles = (model["board"] or {}).get("profile_configs", {})
    return profiles.get(model["project"]["profile"], {})


def _kconfig_sources(model: _Model) -> list[tuple[str, str]]:
    # Compare declared inputs and order, not installation paths. Never execute
    # Kconfig expressions or generate configuration files during a migration.
    inputs = {item["path"]: item for item in model["inputs"]}
    return [
        (inputs[path]["identity"], inputs[path]["sha256"])
        for path in model["kconfig"]["sources"]
    ]


def _configuration(before: Optional[_Model], after: Optional[_Model]) -> dict[str, Any]:
    model = after or before
    data: dict[str, Any] = {
        "state": "unknown",
        "previous_profile": before["project"]["profile"] if before else None,
        "profile": after["project"]["profile"] if after else None,
        "user_config_present": model["kconfig"]["user_config"] is not None if model else None,
        "changed_profile_symbols": None,
        "kconfig_sources_changed": None,
    }
    if before is not None and after is not None:
        old, new = _profile_values(before), _profile_values(after)
        symbols = sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key))
        sources_changed = _kconfig_sources(before) != _kconfig_sources(after)
        changed = data["previous_profile"] != data["profile"] or bool(symbols) or sources_changed
        data.update(
            state="changed" if changed else "unchanged",
            changed_profile_symbols=symbols, kconfig_sources_changed=sources_changed,
        )
    return data


def preview_migration(
    registry: SdkRegistry, root: Path, before: _Pair, after: _Pair,
    resolved: Optional[_Model], cleanup: str,
) -> dict[str, Any]:
    """Reuse the validated destination. Rollback only restores the saved pair."""
    if resolved is None:
        # For --rollback the destination is the previous, saved SDK.
        destination, recovery = _inspect(registry, root, after)
        previous, _ = _inspect(registry, root, before)
    elif before == after:
        destination = previous = resolved
        recovery = {"state": "no-new-backup"}
    else:
        destination = resolved
        previous, recovery = _inspect(registry, root, before)

    toolchain = None
    if destination is not None:
        toolchain = {key: destination["toolchain"][key] for key in ("id", "release", "triple")}
        cpu = destination["target"]["cpu"]
        toolchain.update(isa=cpu["march"], abi=cpu["abi"])
    return {
        "component_check": "passed" if destination else "unverified",
        "components": [item["id"] for item in destination["components"]] if destination else None,
        "required_capabilities": destination["requirements"]["requested"] if destination else None,
        "toolchain": toolchain,
        "configuration": _configuration(previous, destination),
        "build_cleanup": cleanup,
        "rollback_sdk": recovery,
    }
