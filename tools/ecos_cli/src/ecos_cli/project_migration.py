"""Migrate a project's SDK identity without touching sources or build outputs."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Optional

import yaml

from . import build_state, project_model
from .build_contract import BuildLayout
from .file_lock import InvalidLock, LockBusy, exclusive_lock
from .migration_state import (
    BACKUP_NAME,
    MigrationError,
    _backup,
    _digest,
    _json,
    _read,
    _read_backup,
    _regular_directory,
    _sdk_identity,
    rollback_reference as rollback_reference,
)
from .project_index import publish_pin
from .project_metadata import (
    ProjectNotFound,
    parse_project_metadata,
    serialize_project_metadata,
)
from .sdk_pin import (
    PENDING_MIGRATION,
    PROJECT_PIN_RELATIVE_PATH,
    parse_project_pin,
    project_pin_payload,
)
from .sdk_resolver import SdkResolver
from .selection import InvalidProjectArgument


_Snapshot = dict[Path, Optional[str]]


def _journal(before: _Snapshot, after: _Snapshot) -> str:
    # Only contents are stored. No destination paths are read from disk.
    record = {
        "schema_version": 1,
        "before": [before[p] for p in before],
        "after": [after[p] for p in before],
    }
    return _json({**record, "sha256": _digest(record)})


def _pending(text: str, current: _Snapshot) -> tuple[_Snapshot, _Snapshot]:
    """Accept an interrupted install or rollback, never an unknown file state."""
    invalid = "invalid pending SDK migration; refusing to overwrite edits"
    try:
        record = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise MigrationError(invalid) from exc

    def snapshot(key: str) -> _Snapshot:
        items = record.get(key) if isinstance(record, dict) else None
        if (
            not isinstance(items, list) or len(items) != len(current)
            or not isinstance(items[0], str)
            or not all(item is None or isinstance(item, str) for item in items)
        ):
            raise MigrationError(invalid)
        return dict(zip(current, items))

    before, after = snapshot("before"), snapshot("after")
    if _journal(before, after) != text:
        raise MigrationError(invalid)
    for path, value in current.items():
        if value not in (before[path], after[path]):
            raise MigrationError(
                f"file changed since SDK migration: {path}. Refusing to overwrite edits."
            )
    return before, after


def _install(path: Path, temporary: Optional[Path]) -> None:
    if temporary is None:
        path.unlink()
    else:
        temporary.replace(path)


def _replace(path: Path, expected: Optional[str], text: Optional[str]) -> None:
    temporary = None
    try:
        if text is not None:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(text.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            if expected is not None:
                temporary.chmod(stat.S_IMODE(path.lstat().st_mode))
        if _read(path) != expected:
            raise MigrationError(f"project file changed during migration: {path}")
        if path.name == PENDING_MIGRATION:
            assert temporary is not None
            temporary.replace(path)
        else:
            _install(path, temporary)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _apply(journal: Path, text: str, current: _Snapshot, target: _Snapshot) -> None:
    for path, value in target.items():
        if current[path] != value:
            _replace(path, current[path], value)
    if _read(journal) != text or any(_read(p) != value for p, value in target.items()):
        raise MigrationError("project files changed during SDK migration")
    # Removing the record is the commit point. Until then both directions are
    # recoverable, including a process exit after the final file replacement.
    journal.unlink()


def _commit(before: _Snapshot, after: _Snapshot, pending: Optional[str]) -> None:
    folder = next(iter(before)).parent
    _regular_directory(folder)
    journal = folder / PENDING_MIGRATION
    try:
        with exclusive_lock(folder / ".migration.lock", transient=True):
            current = {p: _read(p) for p in before}
            if _read(journal) != pending or (pending is None and current != before):
                raise MigrationError("project files changed while validating the migration")
            if pending is not None:
                _, interrupted = _pending(pending, current)
                if after in (before, interrupted):
                    _apply(journal, pending, current, after)
                    return
                # A different destination was requested. Restore the original
                # pair before beginning another independent transaction.
                _apply(journal, pending, current, before)

            text = _journal(before, after)
            _replace(journal, None, text)
            try:
                _apply(journal, text, before, after)
            except BaseException:
                if _read(journal) == text:
                    current = {p: _read(p) for p in before}
                    _pending(text, current)
                    _apply(journal, text, current, before)
                raise
    except (LockBusy, InvalidLock) as exc:
        raise MigrationError(f"cannot lock project for SDK migration: {exc}") from exc


def _check_build_source(root: Path, destination: Optional[Path]) -> str:
    """CMake cannot reuse a build tree across different SDK source directories."""
    layout = BuildLayout(root)
    cache = layout.cmake_cache
    try:
        if not cache.is_file() or cache.resolve() != cache:
            return "unverified" if os.path.lexists(layout.build_dir) else "not-required"
        paths = build_state.cmake_paths(layout)
    except (OSError, ValueError, RuntimeError):
        # Unrelated output must not prevent restoring metadata. Migration never
        # deletes build files; clean performs its own strict ownership checks.
        return "unverified"
    source = paths.get("CMAKE_HOME_DIRECTORY")
    target = paths.get("ECOS_TARGET_DIR")
    if (
        paths.get("ECOS_PROJECT_CONFIG") != layout.resolved_cmake
        or paths.get("CMAKE_CACHEFILE_DIR") != layout.build_dir
        or source is None
    ):
        return "unverified"
    if source == root or source == destination:
        return "not-required"
    if target is not None and source.is_relative_to(target):
        raise MigrationError(
            f"build directory uses an SDK CMake source: {source}. "
            f'Run \'ecos clean --project "{root}" --dry-run\' with the current SDK, '
            "then clean without --dry-run or move the build directory aside before retrying."
        )
    return "unverified"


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
    pending = _read(pin_path.parent / PENDING_MIGRATION)
    before = {p: _read(p) for p in (project_path, pin_path, backup_path)}
    interrupted = None
    if pending is not None:
        before, interrupted = _pending(pending, before)
    project, pin, backup = before[project_path], before[pin_path], before[backup_path]
    if project is None:
        raise ProjectNotFound(f"ECOS project metadata does not exist: {project_path}")
    metadata = parse_project_metadata(project_path, project)
    previous = _sdk_identity(metadata)

    resolver = SdkResolver()
    context = None
    destination = None
    resolved = None
    original_pair = (project, pin)
    if rollback and interrupted is not None and interrupted[backup_path] is not None:
        # Cancel only the interrupted forward move. The user's previous
        # committed rollback must remain available, even after several retries.
        intended = interrupted[project_path]
        assert intended is not None
        original_pair = (intended, interrupted[pin_path])
        sdk = previous
        previous = _sdk_identity(parse_project_metadata(project_path, intended))
        new_project, new_pin, new_backup = project, pin, backup
    elif rollback:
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
        resolved = project_model.resolve_project(
            context, project_root=root, metadata_override=candidate
        )
        destination = Path(resolved["build"]["cmake"]).parent
        new_project = project if previous == sdk else serialize_project_metadata(candidate)
        payload = project_pin_payload(context)
        # Validate a local pin's format without requiring its old registration.
        existing_pin = parse_project_pin(pin_path, pin) if pin is not None else None
        new_pin = pin if existing_pin == payload else _json(payload)
        new_backup = backup
        if (project, pin) != (new_project, new_pin):
            if backup is not None:
                _read_backup(backup)
            new_backup = _backup(project, pin, _digest([new_project, new_pin]))

    after = {project_path: new_project, pin_path: new_pin, backup_path: new_backup}
    changed = pending is not None or after != before
    # Recovery must remain possible even if the old SDK is no longer installed.
    cleanup = "not-checked"
    if pending is None and changed and previous != sdk:
        cleanup = _check_build_source(root, destination)
    if not dry_run:
        with publish_pin(root, context, registry_path=resolver.registry.path):
            if changed:
                _commit(before, after, pending)
    data: dict[str, Any] = {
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
    if dry_run:
        from .migration_preview import preview_migration

        data["preview"] = preview_migration(
            resolver.registry, root, original_pair, (new_project, new_pin), resolved, cleanup,
        )
    return data
