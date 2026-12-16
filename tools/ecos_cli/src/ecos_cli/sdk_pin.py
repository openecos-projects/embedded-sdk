"""Project pin data shared by selection, project indexing and migration."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from .sdk_context import SdkContext


PENDING_MIGRATION = ".migration-pending.json"
PROJECT_PIN_RELATIVE_PATH = Path(".ecos") / "sdk.json"
PROJECT_PIN_SCHEMA_VERSION = 1


class SdkResolutionError(RuntimeError):
    """No valid SDK can be selected from the configured sources."""


def check_migration(path: Path) -> None:
    if os.path.lexists(path.with_name(PENDING_MIGRATION)):
        raise SdkResolutionError(
            f"unfinished SDK migration at {path.parent}. Retry 'ecos project migrate' or --rollback"
        )


def read_project_pin(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SdkResolutionError(f"cannot read project SDK pin {path}: {exc}") from exc
    except UnicodeError as exc:
        raise SdkResolutionError(f"cannot parse project SDK pin {path}: {exc}") from exc
    return parse_project_pin(path, text)


def parse_project_pin(path: Path, text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise SdkResolutionError(f"cannot parse project SDK pin {path}: {exc}") from exc
    return validate_project_pin(path, payload)


def validate_project_pin(path: Path, payload: Any) -> dict[str, Any]:
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != PROJECT_PIN_SCHEMA_VERSION
    ):
        raise SdkResolutionError(f"unsupported project SDK pin schema: {path}")
    required = {"registration", "sdk_id", "sdk_version"}
    missing = sorted(required - payload.keys())
    if missing:
        raise SdkResolutionError(
            f"project SDK pin {path} is missing: {', '.join(missing)}"
        )
    invalid = [
        field
        for field in sorted(required)
        if not isinstance(payload[field], str) or not payload[field]
    ]
    if invalid:
        raise SdkResolutionError(
            f"project SDK pin {path} fields must be non-empty strings: "
            f"{', '.join(invalid)}"
        )
    return payload


def find_project_pin(start: Path) -> Optional[tuple[Path, dict[str, Any]]]:
    current = start.expanduser().resolve()
    if current.is_file():
        current = current.parent
    for directory in (current, *current.parents):
        candidate = directory / PROJECT_PIN_RELATIVE_PATH
        check_migration(candidate)
        if candidate.is_file():
            return candidate, read_project_pin(candidate)
    return None


def project_pin_payload(context: SdkContext) -> dict[str, Any]:
    if not context.registration_name:
        raise SdkResolutionError("project pin requires a registered SDK")
    return {
        "schema_version": PROJECT_PIN_SCHEMA_VERSION,
        "registration": context.registration_name,
        "sdk_id": context.sdk_id,
        "sdk_version": context.version,
    }
