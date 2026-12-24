"""Public project API and SDK example lookup."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

import yaml

from . import project_service
from .project_metadata import (
    EXAMPLE_SEGMENT_PATTERN as EXAMPLE_SEGMENT_PATTERN,
    PROJECT_NAME_PATTERN as PROJECT_NAME_PATTERN,
    PROJECT_SCHEMA_VERSION as PROJECT_SCHEMA_VERSION,
    ExampleAmbiguous,
    ExampleNotFound,
    ProjectConflict as ProjectConflict,
    ProjectMetadataError,
    ProjectNotFound as ProjectNotFound,
    ProjectWriteError as ProjectWriteError,
    load_project_metadata as load_project_metadata,
    normalize_example_name,
    project_metadata as project_metadata,
    serialize_project_metadata as serialize_project_metadata,
    validate_project_name as validate_project_name,
)
from .project_service import (
    project_info as project_info,
    set_board as set_board,
    set_profile as set_profile,
    set_target as set_target,
)
from .sdk_context import SdkContext
from .selection import (
    SELECTION_PATTERN as SELECTION_PATTERN,
    BoardIndex as BoardIndex,
    BoardManifestError as BoardManifestError,
    BoardNotFound as BoardNotFound,
    HardwareCatalog as HardwareCatalog,
    InvalidProjectArgument,
    ProjectError as ProjectError,
    TargetNotFound as TargetNotFound,
    board_index as board_index,
    resolve_board as resolve_board,
    resolve_target as resolve_target,
    validate_selection as validate_selection,
)


def resolve_example(context: SdkContext, example_name: str) -> Path:
    examples_root = context.resource("examples").resolve()
    candidates: set[Path] = set()

    def add_candidate(path: Path) -> None:
        resolved = path.resolve()
        try:
            resolved.relative_to(examples_root)
        except ValueError as exc:
            raise InvalidProjectArgument(
                f"Example resolves outside the SDK examples directory: {path}"
            ) from exc
        candidates.add(resolved)

    direct = (examples_root / example_name).resolve()
    if direct.is_dir():
        add_candidate(direct)

    for manifest_path in examples_root.rglob("ecos-example.yml"):
        try:
            manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ProjectMetadataError(
                f"cannot parse Example manifest {manifest_path}: {exc}"
            ) from exc
        if isinstance(manifest, dict) and manifest.get("name") == example_name:
            add_candidate(manifest_path.parent)

    if not candidates:
        raise ExampleNotFound(
            f"SDK Example does not exist: {example_name}"
        )
    if len(candidates) > 1:
        locations = ", ".join(str(path) for path in sorted(candidates))
        raise ExampleAmbiguous(
            f"SDK Example name is ambiguous: {example_name} ({locations})"
        )
    return candidates.pop()


def explain_compatibility(
    context: SdkContext, example_name: str, requested_board: str
) -> dict[str, Any]:
    example_name = normalize_example_name(example_name)
    source = resolve_example(context, example_name)
    return project_service.explain_compatibility(context, example_name, source, requested_board)


def create_project(
    context: SdkContext,
    example: str,
    *,
    name: Optional[str] = None,
    parent: Optional[Path] = None,
    board: Optional[str] = None,
    target: Optional[str] = None,
    profile: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
    validator: Optional[Callable[[Path], None]] = None,
    plan_validator: Optional[Callable[[Path, dict[str, Any]], None]] = None,
    source_validator: Optional[Callable[[Path, str], None]] = None,
) -> dict[str, Any]:
    """Validate source and selected hardware before publishing a project.

    Optional callbacks add checks to the same validation used by the CLI.
    """
    example_name = normalize_example_name(example)
    source = resolve_example(context, example_name)
    return project_service.create_from_example(
        context, example_name, source, name=name, parent=parent,
        board=board, target=target, profile=profile, dry_run=dry_run, force=force,
        validator=validator, plan_validator=plan_validator, source_validator=source_validator,
    )
