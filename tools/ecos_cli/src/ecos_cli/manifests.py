"""Shared YAML loading, schema validation and field checks for SDK manifests."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml

from . import schema_contract


class ProjectModelError(RuntimeError):
    """Base error for project model resolution."""


class ManifestValidationError(ProjectModelError):
    """A project resource manifest is malformed or unsafe."""


def read_manifest(
    path: Path, kind: str, *, validate_schema: bool = True
) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestValidationError(f"cannot read {kind} manifest {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ManifestValidationError(f"invalid {kind} manifest YAML {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ManifestValidationError(f"{kind} manifest must be a mapping: {path}")
    if validate_schema:
        validate_schema_for(path, kind, value)
    return value


def validate_schema_for(path: Path, kind: str, value: dict[str, Any]) -> None:
    try:
        schema_contract.validate_manifest(kind.lower(), value, path)
    except schema_contract.SchemaValidationError as exc:
        raise ManifestValidationError(str(exc)) from exc


def check_keys(
    value: dict[str, Any], allowed: set[str], *, kind: str, path: Path
) -> None:
    unknown = sorted(set(value).difference(allowed))
    if unknown:
        raise ManifestValidationError(
            f"{kind} manifest contains unsupported fields at {path}: "
            + ", ".join(unknown)
        )


def string(value: Any, field: str, path: Path, *, optional: bool = False) -> Optional[str]:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value:
        raise ManifestValidationError(
            f"{field} must be a non-empty string in {path}"
        )
    return value


def string_list(value: Any, field: str, path: Path) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise ManifestValidationError(f"{field} must be a string list in {path}")
    if len(value) != len(set(value)):
        raise ManifestValidationError(f"{field} contains duplicate values in {path}")
    return list(value)
