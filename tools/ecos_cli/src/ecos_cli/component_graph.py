"""Walk a component dependency graph without reading or hashing project files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from .manifests import (
    ManifestValidationError,
    ProjectModelError,
    check_keys,
    string,
    string_list,
)
from .selection import validate_selection


CMAKE_TARGET_PATTERN = re.compile(r"^ecos(?:::[a-z][a-z0-9_]*){2,}$")
Candidates = dict[str, list[tuple[Path, dict[str, Any]]]]


class ComponentResolutionError(ProjectModelError):
    """A component dependency cannot be resolved."""


@dataclass(frozen=True)
class Component:
    id: str
    path: Path
    manifest: dict[str, Any]
    name: str
    cmake_target: Optional[str]
    dependencies: list[str]
    private_dependencies: list[str]
    requires: list[str]


def iter_components(
    candidates: Candidates, requested: Iterable[str]
) -> Iterator[Component]:
    """Yield dependencies first, allowing input checks before visiting the next sibling."""
    resolved: set[str] = set()
    cmake_targets: dict[str, str] = {}
    visiting: list[str] = []

    def visit(component_id: str) -> Iterator[Component]:
        if component_id in resolved:
            return
        if component_id in visiting:
            cycle = " -> ".join([*visiting, component_id])
            raise ComponentResolutionError(f"Component dependency cycle: {cycle}")
        matches = candidates.get(component_id, [])
        if not matches:
            raise ComponentResolutionError(f"SDK Component does not exist: {component_id}")
        if len(matches) > 1:
            locations = ", ".join(str(path) for path, _ in matches)
            raise ComponentResolutionError(
                f"SDK Component ID is ambiguous: {component_id} ({locations})"
            )
        path, value = matches[0]
        check_keys(
            value,
            {
                "schema",
                "id",
                "name",
                "sources",
                "include_dirs",
                "defines",
                "cmake_target",
                "dependencies",
                "private_dependencies",
                "requires",
            },
            kind="Component",
            path=path,
        )
        if value.get("schema") != 1 or value.get("id") != component_id:
            raise ManifestValidationError(f"Component schema or ID is invalid: {path}")
        name = string(value.get("name", component_id), "Component.name", path)
        assert name is not None
        cmake_target = string(
            value.get("cmake_target"), "Component.cmake_target", path, optional=True
        )
        if cmake_target is not None:
            if not CMAKE_TARGET_PATTERN.fullmatch(cmake_target):
                raise ManifestValidationError(
                    f"Component.cmake_target is invalid in {path}: {cmake_target!r}"
                )
            existing_component = cmake_targets.get(cmake_target)
            if existing_component is not None and existing_component != component_id:
                raise ComponentResolutionError(
                    f"Component CMake target is ambiguous: {cmake_target} "
                    f"({existing_component}, {component_id})"
                )
            cmake_targets[cmake_target] = component_id
        dependencies = string_list(
            value.get("dependencies"), "Component.dependencies", path
        )
        private_dependencies = string_list(
            value.get("private_dependencies"), "Component.private_dependencies", path
        )
        requirements = string_list(value.get("requires"), "Component.requires", path)
        overlapping_dependencies = sorted(set(dependencies) & set(private_dependencies))
        if overlapping_dependencies:
            raise ManifestValidationError(
                f"Component dependencies cannot be both public and private in {path}: "
                + ", ".join(overlapping_dependencies)
            )
        for item in [*dependencies, *private_dependencies, *requirements]:
            validate_selection("Component dependency", item)
        visiting.append(component_id)
        for dependency in [*dependencies, *private_dependencies]:
            yield from visit(dependency)
        visiting.pop()
        resolved.add(component_id)
        yield Component(
            id=component_id,
            path=path,
            manifest=value,
            name=name,
            cmake_target=cmake_target,
            dependencies=dependencies,
            private_dependencies=private_dependencies,
            requires=requirements,
        )

    for component_id in requested:
        yield from visit(component_id)
