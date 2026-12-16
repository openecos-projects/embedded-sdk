"""Board and Target selection shared by project operations and model validation."""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path
from typing import Any, Optional, TypeVar

import yaml

from .manifests import ManifestValidationError, read_manifest, validate_schema_for
from .sdk_context import SdkContext


SELECTION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class ProjectError(RuntimeError):
    """Base error for project creation."""


class InvalidProjectArgument(ProjectError):
    """A project creation argument is invalid."""


class BoardNotFound(ProjectError):
    """The requested Board is not available in the SDK."""


class BoardManifestError(ProjectError):
    """A Board manifest cannot provide a valid Target."""


class TargetNotFound(ProjectError):
    """The requested Target/SoC is not available in the SDK."""


def validate_selection(name: str, value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not SELECTION_PATTERN.fullmatch(value) or value in {".", ".."}:
        raise InvalidProjectArgument(
            f"{name} must contain only ASCII letters, digits, '.', '_', or '-'"
        )
    return value


def _read_target(context: SdkContext, target_id: str) -> tuple[Path, dict[str, Any]]:
    target_path = context.resource("components") / "soc" / target_id
    if not target_path.is_dir():
        raise TargetNotFound(
            f"SDK Target does not exist: {target_id} "
            f"(expected {target_path})"
        )
    manifest_path = target_path / "ecos-soc.yml"
    try:
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise TargetNotFound(
            f"SDK Target manifest does not exist or cannot be read: {manifest_path}"
        ) from exc
    except yaml.YAMLError as exc:
        raise TargetNotFound(
            f"SDK Target manifest is invalid YAML: {manifest_path}: {exc}"
        ) from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != 1
        or manifest.get("id") != target_id
    ):
        raise TargetNotFound(
            f"SDK Target manifest schema or ID is invalid: {manifest_path}"
        )
    return target_path.resolve() / "ecos-soc.yml", manifest


def _board_identity(
    path: Path, manifest: dict[str, Any]
) -> tuple[str, tuple[str, ...], str]:
    board_id = manifest.get("id")
    target = manifest.get("target")
    aliases = manifest.get("aliases", [])
    if not isinstance(board_id, str) or not board_id:
        raise BoardManifestError(f"Board manifest has no top-level id: {path}")
    if target is not None and not isinstance(target, str):
        raise BoardManifestError(f"Board target must be a string: {path}")
    if not isinstance(aliases, list) or not all(
        isinstance(alias, str) for alias in aliases
    ):
        raise BoardManifestError(f"Board aliases must be a string list: {path}")
    validate_selection("board ID", board_id)
    if target:
        validate_selection("target ID", target)
    for alias in aliases:
        validate_selection("board alias", alias)
    return board_id, tuple(aliases), target or ""


BoardIndex = dict[str, list[tuple[str, str]]]
_Match = TypeVar("_Match")


def _unique_board(requested: str, matches: list[_Match]) -> _Match:
    if not matches:
        raise BoardNotFound(f"SDK Board does not exist: {requested}")
    if len(matches) > 1:
        raise BoardManifestError(
            f"Board ID or alias is ambiguous in the SDK: {requested}"
        )
    return matches[0]


class HardwareCatalog:
    """One selection or model resolution. Never share across commands or callbacks."""

    def __init__(self, context: SdkContext) -> None:
        self.context = context
        self._boards: dict[Path, dict[str, Any]] = {}
        self._targets: dict[str, tuple[Path, dict[str, Any]]] = {}
        self._validated: set[Path] = set()

    @cached_property
    def paths(self) -> tuple[Path, ...]:
        return self.context.board_manifests()

    def _board(self, path: Path) -> dict[str, Any]:
        if path not in self._boards:
            value = read_manifest(path, "Board", validate_schema=False)
            self._boards[path] = value
            self._boards.setdefault(path.resolve(), value)
        return self._boards[path]

    def read_board(self, path: Path) -> dict[str, Any]:
        value = self._board(path)
        if value.get("schema") == 2 and path not in self._validated:
            validate_schema_for(path, "Board", value)
            self._validated.add(path)
        return value

    @cached_property
    def _by_name(self) -> dict[str, list[Path]]:
        index: dict[str, list[Path]] = {}
        for path in self.paths:
            value = self._board(path)
            aliases = value.get("aliases", [])
            names = [value.get("id")]
            if isinstance(aliases, list):
                names.extend(aliases)
            for name in {item for item in names if isinstance(item, str)}:
                index.setdefault(name, []).append(path)
        return index

    @cached_property
    def _selection_paths(self) -> dict[str, list[Path]]:
        # Selection checks identities, including legacy aliases, before full schemas.
        for path in self.paths:
            try:
                _board_identity(path, self._board(path))
            except ManifestValidationError as exc:
                raise BoardManifestError(str(exc)) from exc
        return self._by_name

    @cached_property
    def _model_paths(self) -> dict[str, list[Path]]:
        # Model-only commands validate current schemas, skipping incomplete legacy boards.
        for path in self.paths:
            self.read_board(path)
        return self._by_name

    def find(self, requested: str) -> Path:
        return _unique_board(requested, self._model_paths.get(requested, [])).resolve()

    def _target(self, target: str) -> tuple[Path, dict[str, Any]]:
        target_id = validate_selection("target ID", target)
        assert target_id is not None
        if target_id not in self._targets:
            self._targets[target_id] = _read_target(self.context, target_id)
        return self._targets[target_id]

    def read_target(self, target: str) -> tuple[Path, dict[str, Any]]:
        path, value = self._target(target)
        if path not in self._validated:
            validate_schema_for(path, "Target", value)
            self._validated.add(path)
        return path, value

    def resolve_target(self, target: str) -> str:
        self._target(target)
        return target

    def resolve_board(
        self, board: str, *, index: Optional[BoardIndex] = None
    ) -> tuple[str, str]:
        requested = validate_selection("board ID", board)
        assert requested is not None
        if index is None:
            path = _unique_board(requested, self._selection_paths.get(requested, []))
            value = self._board(path)
            board_id, target = value["id"], value.get("target")
        else:
            board_id, target = _unique_board(requested, index.get(requested, []))
        if not target:
            raise BoardManifestError(
                f"Board {board_id!r} has no top-level target mapping"
            )
        return board_id, self.resolve_target(target)


def board_index(paths: tuple[Path, ...]) -> BoardIndex:
    """Return the public identity-only index for callers supplying their own paths."""
    index: BoardIndex = {}
    for path in paths:
        try:
            value = read_manifest(path, "Board", validate_schema=False)
        except ManifestValidationError as exc:
            raise BoardManifestError(str(exc)) from exc
        board_id, aliases, target = _board_identity(path, value)
        for key in dict.fromkeys((board_id, *aliases)):
            index.setdefault(key, []).append((board_id, target))
    return index


def resolve_target(context: SdkContext, target: str) -> str:
    return HardwareCatalog(context).resolve_target(target)


def resolve_board(
    context: SdkContext, board: str, *, index: Optional[BoardIndex] = None
) -> tuple[str, str]:
    return HardwareCatalog(context).resolve_board(board, index=index)
