"""Read the project metadata and reversible SDK migration backup without writing."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Optional

import yaml

from .project_metadata import ProjectMetadataError, ProjectNotFound
from .sdk_manifest import SDK_VERSION_PATTERN
from .sdk_pin import PROJECT_PIN_RELATIVE_PATH, validate_project_pin
from .selection import ProjectError


BACKUP_NAME = "migration-backup.json"


class MigrationError(ProjectError):
    """An SDK migration or its rollback cannot safely be applied."""


def _regular_directory(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise ProjectNotFound(f"ECOS project directory does not exist: {path}") from exc
    if not stat.S_ISDIR(info.st_mode) or _reparse_point(info):
        raise MigrationError(f"expected a regular project directory: {path}")


def _reparse_point(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _read(path: Path) -> Optional[str]:
    _regular_directory(path.parent)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or _reparse_point(info) or info.st_nlink > 1:
        raise MigrationError(f"refusing to replace a linked or non-regular file: {path}")
    # Preserve the original line endings, including on Windows.
    return path.read_bytes().decode("utf-8")


def _json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _backup(project: str, pin: Optional[str], current_digest: str) -> str:
    # The record never supplies a destination path. Check its integrity separately
    # from the current files, which can change legitimately between migrations.
    record = {
        "schema_version": 1,
        "project": project,
        "pin": pin,
        "migrated_sha256": current_digest,
    }
    return _json({**record, "sha256": _digest(record)})


def _read_backup(backup: str) -> dict[str, Any]:
    try:
        record = json.loads(backup)
    except (ValueError, RecursionError) as exc:
        raise MigrationError("cannot parse the SDK migration backup") from exc
    if (
        not isinstance(record, dict)
        or not isinstance(record.get("project"), str)
        or not isinstance(record.get("pin"), (str, type(None)))
        or not isinstance(record.get("migrated_sha256"), str)
        or _backup(record["project"], record["pin"], record["migrated_sha256"]) != backup
    ):
        raise MigrationError("invalid SDK migration backup; refusing to overwrite edits")
    return record


def _sdk_identity(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("sdk"), dict):
        raise ProjectMetadataError("project SDK identity is missing")
    sdk = value["sdk"]
    version = sdk.get("version")
    if (
        set(sdk) != {"id", "version", "registration"}
        or not isinstance(sdk.get("id"), str)
        or not isinstance(version, str)
        or not SDK_VERSION_PATTERN.fullmatch(version)
        or not version.startswith("3.")
        or not isinstance(sdk.get("registration"), (str, type(None)))
    ):
        raise MigrationError("migration requires a valid SDK 3.x project identity")
    return sdk


def rollback_reference(root: Path) -> Optional[dict[str, Any]]:
    """Return the SDK that an unchanged migration can restore, if any."""
    pin = root / PROJECT_PIN_RELATIVE_PATH
    backup_path = pin.with_name(BACKUP_NAME)
    backup = _read(backup_path)
    if backup is None:
        return None
    record = _read_backup(backup)
    if record["migrated_sha256"] != _digest([_read(pin.with_name("project.yml")), _read(pin)]):
        return None
    if record["pin"] is not None:
        return validate_project_pin(backup_path, json.loads(record["pin"]))
    try:
        sdk = _sdk_identity(yaml.safe_load(record["project"]))
    except yaml.YAMLError as exc:
        raise MigrationError("invalid project metadata in migration backup") from exc
    return {
        "registration": sdk["registration"], "sdk_id": sdk["id"], "sdk_version": sdk["version"],
    }
