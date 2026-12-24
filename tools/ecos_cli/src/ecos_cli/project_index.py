"""Remember local project paths, never cached SDK selections."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence

from .sdk_context import SdkContext
from .sdk_registry import SdkRegistry, SdkRegistryError, matches_registration
from .sdk_pin import (
    PENDING_MIGRATION,
    PROJECT_PIN_RELATIVE_PATH,
    SdkResolutionError,
    check_migration,
    read_project_pin,
)


def _index_path(registry: SdkRegistry) -> Path:
    return registry.path.with_name(registry.path.name + ".projects.json")


def _regular_file(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"expected a regular file: {path}")
    return True


def _load(path: Path) -> set[Path]:
    try:
        if not _regular_file(path):
            return set()
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict) or data.get("schema_version") != 1
            or not isinstance(data.get("projects"), list)
            or not all(isinstance(p, str) and "\x00" not in p and Path(p).is_absolute()
                       for p in data["projects"])
        ):
            raise ValueError("invalid project index schema or paths")
        return {Path(root) for root in data["projects"]}
    except (OSError, ValueError, RecursionError) as exc:
        raise SdkRegistryError(f"cannot read SDK project index {path}: {exc}") from exc


def _save(path: Path, projects: set[Path]) -> None:
    payload = {"schema_version": 1, "projects": sorted(map(str, projects))}
    staged = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as out:
            staged = Path(out.name)
            out.write((json.dumps(payload, indent=2) + "\n").encode())
        staged.replace(path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


@contextmanager
def publish_pin(
    root: Path, context: Optional[SdkContext], *, registry_path: Optional[Path] = None
) -> Iterator[None]:
    """Serialize pin publication with uninstall, including a failed first publication."""
    if context is not None:
        registry_path = context.registry_path
    if registry_path is None:
        # Hand-built Python contexts do not imply access to the default registry.
        yield
        return
    registry = SdkRegistry(registry_path)
    index = _index_path(registry)
    try:
        with registry._lock():
            if context is not None:
                entry = registry.load()["sdks"].get(context.registration_name)
                if (not entry or not matches_registration(context, entry)
                        or Path(entry["root"]) != context.root):
                    raise SdkResolutionError("SDK registration changed during project update")
            paths = _load(index)
            if root in paths:
                yield
                return
            had_index = index.exists()
            _save(index, paths | {root})
            try:
                yield
            except BaseException:
                # Keep an interrupted first migration discoverable for uninstall.
                if os.path.lexists(root / ".ecos" / PENDING_MIGRATION):
                    raise
                if had_index:
                    _save(index, paths)
                else:
                    index.unlink(missing_ok=True)
                raise
    except (OSError, SdkRegistryError) as exc:
        raise SdkResolutionError(f"cannot publish SDK pin for {root}: {exc}") from exc


def _selection(root: Path) -> Optional[dict[str, Any]]:
    pin = root / PROJECT_PIN_RELATIVE_PATH
    check_migration(pin)
    if _regular_file(pin):
        return read_project_pin(pin)
    if _regular_file(pin.with_name("project.yml")):
        from .project_metadata import ProjectError, load_project_metadata

        try:
            sdk = load_project_metadata(root)[1]["sdk"]
        except ProjectError as exc:
            raise SdkResolutionError(str(exc)) from exc
        if (
            not isinstance(sdk["id"], str) or not sdk["id"]
            or not isinstance(sdk["version"], str) or not sdk["version"]
            or not isinstance(sdk["registration"], (str, type(None)))
        ):
            raise SdkResolutionError(f"invalid project SDK metadata at {root}")
        return {
            "registration": sdk["registration"],
            "sdk_id": sdk["id"],
            "sdk_version": sdk["version"],
        }
    return None


class ProjectReferences:
    """Live selections and rollback requirements for one read-only operation."""

    def __init__(self) -> None:
        self.pinned: dict[str, dict[str, Any]] = {}
        self.rollback: dict[str, dict[str, Any]] = {}
        self.unverified: set[str] = set()

    def matching(
        self, name: str, entry: dict[str, Any]
    ) -> tuple[list[str], list[str], list[str]]:
        def paths(selections: dict[str, dict[str, Any]]) -> list[str]:
            return sorted(
                path for path, pin in selections.items()
                if pin["registration"] in (name, None)
                and pin["sdk_id"] == entry["sdk_id"]
                and pin["sdk_version"] == entry["sdk_version"]
            )

        return paths(self.pinned), paths(self.rollback), sorted(self.unverified)


def inspect_projects(registry: SdkRegistry, projects: Sequence[Path]) -> ProjectReferences:
    """Read each known project once, including parents of explicit project paths."""
    indexed = _load(_index_path(registry))
    refs = ProjectReferences()
    visited: dict[Path, bool] = {}

    def inspect(root: Path) -> bool:
        if root not in visited:
            visited[root] = read_selection(root)
        return visited[root]

    def read_selection(root: Path) -> bool:
        # Avoid probing remote shares from an index while holding the registry lock.
        if root.drive.startswith("\\\\"):
            refs.unverified.add(str(root))
            return True
        try:
            pin = _selection(root)
            if pin is None:
                return False
            refs.pinned[str(root)] = pin
            if _regular_file(root / ".ecos/migration-backup.json"):
                from .migration_state import ProjectError, rollback_reference

                try:
                    previous = rollback_reference(root)
                    if previous is not None:
                        refs.rollback[str(root)] = previous
                except ProjectError:
                    refs.unverified.add(str(root))
        except (OSError, SdkResolutionError, ValueError, RecursionError):
            refs.unverified.add(str(root))
        return True

    # An indexed path may have been moved, deleted or repinned. Never substitute
    # its parent project, or trust a remembered SDK name.
    for root in indexed:
        inspect(root)
    for position, start in enumerate((Path.cwd(), *projects)):
        try:
            start = start.expanduser().resolve()
            exists = start.is_dir()
        except (OSError, RuntimeError, ValueError) as exc:
            raise SdkRegistryError(f"cannot inspect project directory {start}: {exc}") from exc
        if not exists:
            raise SdkRegistryError(f"project directory does not exist: {start}")
        if not any(inspect(root) for root in (start, *start.parents)) and position:
            raise SdkRegistryError(f"no SDK pin or project metadata found at {start}")
    return refs


def project_references(
    registry: SdkRegistry, name: str, entry: dict[str, Any], projects: Sequence[Path]
) -> tuple[list[str], list[str], list[str]]:
    return inspect_projects(registry, projects).matching(name, entry)
