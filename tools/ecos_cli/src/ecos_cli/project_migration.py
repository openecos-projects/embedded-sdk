"""Migrate a project's SDK identity without touching its sources or build outputs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Optional

import yaml

from . import project_model
from .project_index import publish_pin
from .project_metadata import (
    ProjectMetadataError,
    ProjectNotFound,
    load_project_metadata,
    serialize_project_metadata,
)
from .sdk_manifest import SDK_VERSION_PATTERN
from .sdk_resolver import (
    PROJECT_PIN_RELATIVE_PATH,
    SdkResolver,
    find_project_pin,
    project_pin_payload,
    validate_project_pin,
)
from .selection import InvalidProjectArgument, ProjectError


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
    except ValueError as exc:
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


def _stage(stack: ExitStack, path: Path, text: Optional[str]) -> Optional[Path]:
    if text is None:
        return None
    with tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    ) as stream:
        temporary = Path(stream.name)
        stack.callback(temporary.unlink, missing_ok=True)
        stream.write(text.encode("utf-8"))
    if path.exists():
        temporary.chmod(stat.S_IMODE(path.lstat().st_mode))
    return temporary


def _install(path: Path, temporary: Optional[Path]) -> None:
    if temporary is None:
        path.unlink()
    else:
        temporary.replace(path)


def _commit(before: dict[Path, Optional[str]], after: dict[Path, Optional[str]]) -> None:
    """Stage both directions before the first replacement. Publish the backup last."""
    folder = next(iter(before)).parent
    _regular_directory(folder)
    with ExitStack() as stack:
        lock = folder / ".migration.lock"
        try:
            lock.touch(exist_ok=False)
        except FileExistsError as exc:
            raise MigrationError(f"project migration lock already exists: {lock}") from exc
        stack.callback(lock.unlink)
        if any(_read(path) != text for path, text in before.items()):
            raise MigrationError("project files changed while validating the migration")
        pending = {
            path: (_stage(stack, path, before[path]), _stage(stack, path, text))
            for path, text in after.items() if text != before[path]
        }
        installed = []
        try:
            for path, (_, new_file) in pending.items():
                if _read(path) != before[path]:
                    raise MigrationError(f"project file changed during migration: {path}")
                _install(path, new_file)
                installed.append(path)
        except BaseException:
            for path in reversed(installed):
                if _read(path) == after[path]:
                    _install(path, pending[path][0])
            raise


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


def migrate_project(
    selector: Optional[str] = None,
    *,
    project_root: Path,
    rollback: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Validate against a registered 3.x SDK or restore the last metadata pair."""
    if rollback == bool(selector):
        raise InvalidProjectArgument("specify one registered SDK selector or --rollback")
    _regular_directory(project_root.expanduser())
    root = project_root.expanduser().resolve()
    pin_path = root / PROJECT_PIN_RELATIVE_PATH
    project_path = pin_path.parent / "project.yml"
    backup_path = pin_path.parent / BACKUP_NAME
    project = _read(project_path)
    if project is None:
        raise ProjectNotFound(f"ECOS project metadata does not exist: {project_path}")
    pin = _read(pin_path)
    backup = _read(backup_path)
    before = {project_path: project, pin_path: pin, backup_path: backup}
    _, metadata = load_project_metadata(root)
    previous = _sdk_identity(metadata)

    resolver = SdkResolver()
    context = None
    if rollback:
        if backup is None:
            raise MigrationError(f"no SDK migration to roll back: {backup_path}")
        record = _read_backup(backup)
        if record["migrated_sha256"] != _digest([project, pin]):
            raise MigrationError("project metadata or SDK pin changed; refusing to overwrite edits")
        new_project, new_pin = record["project"], record["pin"]
        try:
            original = yaml.safe_load(new_project)
        except yaml.YAMLError as exc:
            raise MigrationError("invalid project metadata in migration backup") from exc
        sdk = _sdk_identity(original)
        if sdk["id"] != previous["id"]:
            raise MigrationError("migration backup belongs to a different SDK")
        new_backup = None
    else:
        assert selector is not None
        context = resolver.resolve_registered(selector, source="migration")
        if context.sdk_id != previous["id"] or not context.version.startswith("3."):
            raise MigrationError("migration requires the same SDK id and a 3.x target version")
        sdk = {
            "id": context.sdk_id,
            "version": context.version,
            "registration": context.registration_name,
        }
        candidate = {**metadata, "sdk": sdk}
        project_model.resolve_project(context, project_root=root, metadata_override=candidate)
        new_project = project if previous == sdk else serialize_project_metadata(candidate)
        payload = project_pin_payload(context)
        # Validate a local pin's format without requiring its old registration.
        existing_pin = find_project_pin(root) if pin is not None else None
        new_pin = pin if existing_pin == (pin_path, payload) else _json(payload)
        new_backup = backup
        if (project, pin) != (new_project, new_pin):
            if backup is not None:
                _read_backup(backup)
            new_backup = _backup(project, pin, _digest([new_project, new_pin]))

    after = {project_path: new_project, pin_path: new_pin, backup_path: new_backup}
    changed = after != before
    if not dry_run:
        with publish_pin(root, context, registry_path=resolver.registry.path):
            if changed:
                _commit(before, after)
    return {
        "path": str(root),
        "metadata": str(project_path),
        "pin": str(pin_path),
        "backup": str(backup_path),
        "previous": previous,
        "sdk": sdk,
        "changed": changed,
        "dry_run": dry_run,
        "rollback": rollback,
    }
