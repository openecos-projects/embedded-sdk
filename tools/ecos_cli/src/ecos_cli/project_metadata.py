"""ECOS project metadata, shared names and validation errors."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

import yaml

from .sdk_context import SdkContext
from .selection import InvalidProjectArgument, ProjectError


PROJECT_SCHEMA_VERSION = 2
EXAMPLE_SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
PROJECT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ExampleNotFound(ProjectError):
    """The requested SDK example does not exist."""


class ExampleAmbiguous(ProjectError):
    """More than one SDK example uses the requested name."""


class ProjectConflict(ProjectError):
    """The target project path already exists."""


class ProjectWriteError(ProjectError):
    """The project could not be written completely."""


class ProjectNotFound(ProjectError):
    """The selected directory is not an ECOS project."""


class ProjectMetadataError(ProjectError):
    """The project metadata cannot be read or updated."""


def normalize_example_name(value: str) -> str:
    if not value or "/" in value or "\\" in value:
        raise InvalidProjectArgument(
            "example name must not include a parent directory"
        )
    if value in {".", ".."} or not EXAMPLE_SEGMENT_PATTERN.fullmatch(value):
        raise InvalidProjectArgument(
            "example name must contain only ASCII letters, digits, '.', '_', or '-'"
        )
    return value


def validate_project_name(value: str) -> str:
    if not PROJECT_NAME_PATTERN.fullmatch(value) or value in {".", ".."}:
        raise InvalidProjectArgument(
            "project name must be one ASCII path segment containing only "
            "letters, digits, '.', '_', or '-'"
        )
    return value


def project_metadata(
    context: SdkContext,
    *,
    example_name: str,
    project_name: str,
    board: Optional[str],
    target: Optional[str],
    profile: Optional[str],
) -> dict[str, Any]:
    return {
        "schema": PROJECT_SCHEMA_VERSION,
        "name": project_name,
        "example": example_name,
        "board": board,
        "target": target,
        "profile": profile,
        "sdk": {
            "id": context.sdk_id,
            "version": context.version,
            "registration": context.registration_name,
        },
    }


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise TypeError(f"unsupported project metadata value: {type(value).__name__}")


def serialize_project_metadata(metadata: dict[str, Any]) -> str:
    sdk = metadata["sdk"]
    return "\n".join(
        (
            f"schema: {_yaml_scalar(metadata['schema'])}",
            f"name: {_yaml_scalar(metadata['name'])}",
            f"example: {_yaml_scalar(metadata['example'])}",
            f"board: {_yaml_scalar(metadata['board'])}",
            f"target: {_yaml_scalar(metadata['target'])}",
            f"profile: {_yaml_scalar(metadata['profile'])}",
            "sdk:",
            f"  id: {_yaml_scalar(sdk['id'])}",
            f"  version: {_yaml_scalar(sdk['version'])}",
            f"  registration: {_yaml_scalar(sdk['registration'])}",
            "",
        )
    )


def load_project_metadata(project_root: Path) -> tuple[Path, dict[str, Any]]:
    root = project_root.expanduser().resolve()
    metadata_path = root / ".ecos" / "project.yml"
    if not root.is_dir() or not metadata_path.is_file():
        raise ProjectNotFound(
            f"ECOS project metadata does not exist: {metadata_path}"
        )
    try:
        text = metadata_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProjectMetadataError(
            f"cannot read project metadata {metadata_path}: {exc}"
        ) from exc
    return metadata_path, parse_project_metadata(metadata_path, text)


def parse_project_metadata(metadata_path: Path, text: str) -> dict[str, Any]:
    """Apply the same checks to disk metadata and a pending migration snapshot."""
    try:
        metadata = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ProjectMetadataError(
            f"invalid project metadata YAML {metadata_path}: {exc}"
        ) from exc
    if not isinstance(metadata, dict):
        raise ProjectMetadataError(
            f"project metadata must be a mapping: {metadata_path}"
        )
    schema = metadata.get("schema")
    if schema not in {1, PROJECT_SCHEMA_VERSION}:
        raise ProjectMetadataError(
            f"unsupported project metadata schema {schema!r}: {metadata_path}"
        )
    if schema == 1:
        metadata.setdefault("target", None)
    required = {"schema", "name", "example", "board", "target", "profile"}
    missing = sorted(required.difference(metadata))
    sdk = metadata.get("sdk")
    if (
        missing
        or not isinstance(sdk, dict)
        or not {"id", "version", "registration"}.issubset(sdk)
    ):
        details = ", ".join(missing) if missing else "sdk"
        raise ProjectMetadataError(
            f"project metadata is missing required fields: {details}"
        )
    allowed = required | {"target", "sdk"}
    unknown = sorted(set(metadata).difference(allowed))
    if unknown:
        raise ProjectMetadataError(
            f"project metadata contains unsupported fields: {', '.join(unknown)}"
        )
    return metadata


def write_metadata_atomic(path: Path, metadata: dict[str, Any]) -> None:
    temporary_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary.write(serialize_project_metadata(metadata))
            temporary_path = Path(temporary.name)
        temporary_path.replace(path)
    except OSError as exc:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise ProjectMetadataError(
            f"cannot update project metadata {path}: {exc}"
        ) from exc
