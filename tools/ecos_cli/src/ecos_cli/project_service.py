"""Project creation, selection changes and verified status for CLI and Python."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from . import artifacts, configuration, hardware_model, project_model
from .build_contract import BuildLayout
from .project_metadata import (
    PROJECT_SCHEMA_VERSION,
    ProjectConflict,
    ProjectMetadataError,
    ProjectWriteError,
    load_project_metadata,
    project_metadata,
    serialize_project_metadata,
    validate_project_name,
    write_metadata_atomic,
)
from .sdk_context import SdkContext
from .project_index import publish_pin
from .sdk_resolver import SdkResolutionError, _write_pin_file
from .selection import HardwareCatalog, InvalidProjectArgument, validate_selection


def _update_selection(
    context: SdkContext,
    changes: dict[str, Optional[str]],
    *,
    project_root: Optional[Path],
    validator: Optional[Callable[[dict[str, Any]], None]],
    dry_run: bool,
    catalog: Optional[HardwareCatalog] = None,
) -> dict[str, Any]:
    metadata_path, metadata = load_project_metadata(project_root or Path.cwd())
    previous = {key: metadata[key] for key in changes}
    old_schema = metadata["schema"]
    metadata["schema"] = PROJECT_SCHEMA_VERSION
    metadata.update(changes)

    # Validate even for previews and unchanged selections, before any schema upgrade.
    if validator is not None:
        validator(metadata)
        catalog = None  # The callback can change the selected hardware manifests.
    project_model.resolve_project(
        context, project_root=project_root, metadata_override=metadata, catalog=catalog
    )
    changed = changes != previous
    if not dry_run and (changed or old_schema != PROJECT_SCHEMA_VERSION):
        write_metadata_atomic(metadata_path, metadata)
    return {
        "path": str(metadata_path.parent.parent),
        "metadata": str(metadata_path),
        **changes,
        "previous": previous["profile"] if "profile" in changes else previous,
        "changed": changed,
        "dry_run": dry_run,
    }


def set_board(
    context: SdkContext,
    board: str,
    *,
    project_root: Optional[Path] = None,
    validator: Optional[Callable[[dict[str, Any]], None]] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    catalog = HardwareCatalog(context)
    board_id, target = catalog.resolve_board(board)
    return _update_selection(
        context, {"board": board_id, "target": target}, project_root=project_root,
        validator=validator, dry_run=dry_run, catalog=catalog,
    )


def set_target(
    context: SdkContext,
    target: str,
    *,
    project_root: Optional[Path] = None,
    validator: Optional[Callable[[dict[str, Any]], None]] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    catalog = HardwareCatalog(context)
    target_id = catalog.resolve_target(target)
    return _update_selection(
        context, {"board": None, "target": target_id}, project_root=project_root,
        validator=validator, dry_run=dry_run, catalog=catalog,
    )


def set_profile(
    context: SdkContext,
    profile: str,
    *,
    project_root: Optional[Path] = None,
    validator: Optional[Callable[[dict[str, Any]], None]] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    profile_id = validate_selection("profile", profile)
    assert profile_id is not None
    return _update_selection(
        context, {"profile": profile_id}, project_root=project_root,
        validator=validator, dry_run=dry_run,
    )


def _path_exists(path: Path) -> bool:
    return os.path.lexists(path)


def _remove_path(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


@contextmanager
def _stage_project(
    destination: Path, destination_exists: bool, context: SdkContext
) -> Iterator[Path]:
    """Publish a validated staging directory, restoring the old project on failure."""
    project_parent = destination.parent
    project_name = destination.name
    try:
        temporary = Path(
            tempfile.mkdtemp(prefix=f".{project_name}.ecos-create-", dir=project_parent)
        )
    except OSError as exc:
        raise ProjectWriteError(
            f"cannot create temporary project in {project_parent}: {exc}"
        ) from exc
    backup: Optional[Path] = None
    installed = False
    try:
        yield temporary

        with publish_pin(destination, context):
            if destination_exists:
                backup = project_parent / (
                    f".{project_name}.ecos-backup-{uuid.uuid4().hex}"
                )
                destination.replace(backup)
            try:
                temporary.replace(destination)
                installed = True
            except OSError:
                if (
                    backup is not None
                    and _path_exists(backup)
                    and not _path_exists(destination)
                ):
                    backup.replace(destination)
                    backup = None
                raise
        if backup is not None:
            _remove_path(backup)
            backup = None
    except (OSError, shutil.Error, SdkResolutionError) as exc:
        raise ProjectWriteError(f"cannot create project {destination}: {exc}") from exc
    finally:
        if not installed and _path_exists(temporary):
            _remove_path(temporary)
        if (
            backup is not None
            and _path_exists(backup)
            and not _path_exists(destination)
        ):
            backup.replace(destination)


def explain_compatibility(
    context: SdkContext, example_name: str, source: Path, requested_board: str
) -> dict[str, Any]:
    """Resolve the default configuration without selecting a project destination."""
    catalog = HardwareCatalog(context)
    board, target = catalog.resolve_board(requested_board)
    get_candidates = project_model.component_discovery(context)
    project_model.validate_example_source(
        context, source, example_name, get_candidates=get_candidates
    )
    metadata = project_metadata(
        context, example_name=example_name, project_name=example_name,
        board=board, target=target, profile=None,
    )
    reasons: list[dict[str, str]] = []
    try:
        project_model.resolve_project(
            context, example_source=source, metadata_override=metadata,
            get_candidates=get_candidates, catalog=catalog,
        )
    except hardware_model.CapabilityMismatchError as exc:
        if exc.excluded:
            reasons.append({
                "kind": "explicit_exclusion", "name": board,
                "check": "Example.unsupported_boards",
            })
        elif exc.missing:
            reasons = hardware_model.missing_reasons(catalog, exc.missing)
        else:
            raise
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "example": example_name, "board": board, "target": target,
        "compatible": not reasons, "reasons": reasons,
    }


def create_from_example(
    context: SdkContext,
    example_name: str,
    source: Path,
    *,
    name: Optional[str],
    parent: Optional[Path],
    board: Optional[str],
    target: Optional[str],
    profile: Optional[str],
    dry_run: bool,
    force: bool,
    validator: Optional[Callable[[Path], None]],
    plan_validator: Optional[Callable[[Path, dict[str, Any]], None]],
    source_validator: Optional[Callable[[Path, str], None]],
) -> dict[str, Any]:
    if source_validator is not None:
        source_validator(source, example_name)
    get_candidates = project_model.component_discovery(context)
    project_model.validate_example_source(
        context, source, example_name, get_candidates=get_candidates
    )
    project_name = validate_project_name(
        name if name is not None else example_name
    )
    if board is not None and target is not None:
        raise InvalidProjectArgument("--board and --target are mutually exclusive")
    catalog = HardwareCatalog(context)
    selected_board: Optional[str] = None
    selected_target: Optional[str] = None
    if board is not None:
        selected_board, selected_target = catalog.resolve_board(board)
    elif target is not None:
        selected_target = catalog.resolve_target(target)
    selected_profile = validate_selection("profile", profile)
    project_parent = (parent or Path.cwd()).expanduser().resolve()
    if not project_parent.is_dir():
        raise InvalidProjectArgument(
            f"project parent directory does not exist: {project_parent}"
        )
    destination = project_parent / project_name
    destination_exists = _path_exists(destination)
    if destination_exists and not force:
        raise ProjectConflict(f"project path already exists: {destination}")

    metadata = project_metadata(
        context,
        example_name=example_name,
        project_name=project_name,
        board=selected_board,
        target=selected_target,
        profile=selected_profile,
    )
    data: dict[str, Any] = {
        "name": project_name,
        "example": example_name,
        "source": str(source),
        "path": str(destination),
        "metadata": str(destination / ".ecos" / "project.yml"),
        "board": selected_board,
        "target": selected_target,
        "profile": selected_profile,
        "sdk": {
            "sdk_id": context.sdk_id,
            "sdk_version": context.version,
            "registration_name": context.registration_name,
        },
        "replaced": destination_exists,
        "force": force,
        "dry_run": dry_run,
        "changed": False,
    }
    if dry_run:
        if plan_validator is not None:
            plan_validator(source, metadata)
        if selected_target is not None:
            project_model.resolve_project(
                context, example_source=source, metadata_override=metadata,
                get_candidates=get_candidates if plan_validator is None else None,
                catalog=catalog if plan_validator is None else None,
            )
        return data

    with _stage_project(destination, destination_exists, context) as temporary:
        shutil.copytree(
            source, temporary, dirs_exist_ok=True, copy_function=shutil.copy2
        )
        metadata_path = temporary / ".ecos" / "project.yml"
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        with metadata_path.open("w", encoding="utf-8", newline="\n") as metadata_file:
            metadata_file.write(serialize_project_metadata(metadata))
        if context.registration_name:
            # Only the final destination may appear in the local project index.
            _write_pin_file(temporary, context)
        if validator is not None:
            validator(temporary)
        if selected_target is not None:
            # A staged project can add a board under a discovery root.
            reuse_catalog = validator is None and not (temporary / "ecos-board.yml").exists()
            project_model.resolve_project(
                context, project_root=temporary,
                get_candidates=get_candidates if validator is None else None,
                catalog=catalog if reuse_catalog else None,
            )

    data["changed"] = True
    return data


def project_info(sdk_context: SdkContext, root: Path) -> dict[str, Any]:
    root = root.expanduser().resolve()
    resolved = project_model.resolve_project(sdk_context, project_root=root)
    source_fingerprint = resolved["source_fingerprint"]

    def read_json(path: Path) -> Optional[dict[str, Any]]:
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectMetadataError(f"cannot read {path}: {exc}") from exc
        if not isinstance(value, dict):
            raise ProjectMetadataError(f"expected JSON object in {path}")
        return value

    layout = BuildLayout(root)
    generated = read_json(layout.resolved_project)
    artifact_data = read_json(layout.artifact_manifest)
    fingerprint = None
    if generated is not None and generated.get("source_fingerprint") == source_fingerprint:
        try:
            verified = configuration.validate_generated_configuration(layout, generated)
        except configuration.ConfigurationError:
            pass  # Missing or stale generated state needs a new configure.
        else:
            fingerprint = verified["configuration"]["fingerprint"]

    outputs: dict[str, str] = {}
    if (
        fingerprint is not None
        and artifact_data is not None
        and artifact_data.get("source_fingerprint") == source_fingerprint
        and artifact_data.get("configuration_fingerprint") == fingerprint
    ):
        try:
            manifest = artifacts.validate_manifest(layout, artifact_data, context=sdk_context)
        except artifacts.ArtifactError:
            pass  # Do not advertise stale or corrupt outputs.
        else:
            outputs["elf"] = str((root / manifest["files"]["elf"]["path"]).resolve())

    selected = resolved["project"]
    return {
        "path": str(root),
        "name": selected["name"],
        "example": selected["example"],
        "sdk": {key: resolved["sdk"][key] for key in ("id", "version", "kind")},
        "board": selected["board"],
        "target": selected["target"],
        "profile": selected["profile"],
        "configured": fingerprint is not None,
        "built": bool(outputs),
        "outputs": outputs,
    }
