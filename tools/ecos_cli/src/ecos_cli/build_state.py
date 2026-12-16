"""Reconcile Ninja's timestamp-based build with ECOS content fingerprints."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from .build_contract import BuildLayout
from .sdk_context import SdkContext


@dataclass(frozen=True)
class BuildPlan:
    configure: bool
    clean_first: bool


def cmake_paths(layout: BuildLayout) -> dict[str, Path]:
    """Read project and Target locations, rejecting ambiguous cache entries."""
    root = layout.root
    build_dir = layout.build_dir
    config = layout.resolved_cmake
    cache_file = layout.cmake_cache
    project_paths = {
        "CMAKE_HOME_DIRECTORY": Path(),
        "CMAKE_CACHEFILE_DIR": build_dir.relative_to(root),
        "ECOS_PROJECT_CONFIG": config.relative_to(root),
    }
    paths: dict[str, Path] = {}
    for line in cache_file.read_text(encoding="utf-8").splitlines():
        key, _, entry = line.partition(":")
        if key not in project_paths and key != "ECOS_TARGET_DIR":
            continue
        _, _, value = entry.partition("=")
        path = Path(value)
        if key in paths or not path.is_absolute() or ".." in path.parts:
            return {}
        # CMake may record the project through an alias such as macOS /var.
        # Resolve only that prefix. Paths below it must still match exactly.
        if key in project_paths:
            suffix = project_paths[key]
            prefix = path
            for _ in suffix.parts:
                prefix = prefix.parent
            if prefix / suffix == path and prefix.resolve() == root:
                path = root / suffix
        paths[key] = path
    return paths


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _roots(layout: BuildLayout, context: SdkContext) -> dict[str, Path]:
    return {
        "project": layout.root,
        "sdk": context.root,
        "user-bsp": context.user_bsp_root.resolve(),
    }


def verify_dependencies(layout: BuildLayout, context: SdkContext, state: Any) -> None:
    """Check transitive dependencies without trusting absolute paths from disk."""
    roots = _roots(layout, context)
    extra = state.get("dependencies") if isinstance(state, dict) else None
    if not isinstance(extra, dict):
        raise ValueError("invalid native build dependencies")
    for key, digest in extra.items():
        scope, _, suffix = key.partition(":")
        root = roots.get(scope)
        relative = Path(suffix)
        if root is None or not suffix or relative.anchor or ".." in relative.parts:
            raise ValueError(f"invalid build input: {key}")
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file() or _digest(path) != digest:
            raise ValueError(f"stale build input: {key}")


def _dependencies(
    layout: BuildLayout, context: SdkContext, ninja: str,
    resolved: dict[str, Any], environment: dict[str, str],
) -> dict[str, str]:
    """Read compiler depfiles via Ninja plus CMake's regeneration dependencies."""
    def query(*args: str) -> list[str]:
        result = subprocess.run(
            [ninja, "-t", *args], cwd=layout.build_dir, env=environment,
            capture_output=True, check=False,
        )
        if result.returncode:
            raise ValueError(f"Ninja dependency query failed: {result.stderr.decode(errors='replace')}")
        return result.stdout.decode("utf-8").splitlines()

    deps = {line[4:] for line in query("deps") if line.startswith("    ")}
    if not deps:
        raise ValueError("Ninja recorded no compiler dependencies")
    deps.update(
        line[6:] for line in query("query", "build.ninja")
        if line.startswith("    | ")
    )
    known = {Path(item["path"]) for item in resolved["inputs"]}
    roots = _roots(layout, context)
    extra = {}
    for entry in deps:
        path = Path(os.path.abspath(layout.build_dir / entry))
        if path in known or path.is_relative_to(layout.build_dir):
            continue
        # External compiler headers and CMake's own modules belong to the
        # installed tools. Only persist files inside the current input roots.
        for scope, root in roots.items():
            if path.is_relative_to(root):
                relative = path.relative_to(root)
                actual = path.resolve()
                if not actual.is_relative_to(root) or not actual.is_file():
                    raise ValueError(f"invalid native build input: {path}")
                extra[f"{scope}:{relative.as_posix()}"] = _digest(actual)
                break
    return extra


def _graph(layout: BuildLayout, command: list[str], ninja: str, compiler: Path) -> str:
    # Bind reuse to tool identities and the exact native graph, including
    # Ninja logs so a partially completed build cannot reuse an old decision.
    h = hashlib.sha256(json.dumps(command).encode())
    for path in (Path(command[0]), Path(ninja), compiler):
        info = path.stat()
        h.update(json.dumps([str(path), info.st_size, info.st_mtime_ns]).encode())
    for name in (
        "build.ninja", "CMakeCache.txt", "CMakeFiles/rules.ninja", ".ninja_log", ".ninja_deps",
    ):
        h.update(_digest(layout.build_dir / name).encode())
    return h.hexdigest()


def plan(
    layout: BuildLayout, resolved: dict[str, Any], command: list[str],
    ninja: str, compiler: Path, previous: Optional[dict[str, Any]],
) -> BuildPlan:
    """Only reuse the native graph if its inputs and prior outputs are verified."""
    if not layout.build_dir.exists() or all(
        path == layout.incomplete_build for path in layout.build_dir.iterdir()
    ):
        return BuildPlan(True, False)
    rebuild = BuildPlan(True, True)
    state = previous.get("native_build") if previous else None
    if not isinstance(state, dict):
        return rebuild
    try:
        if state.get("graph") != _graph(layout, command, ninja, compiler):
            return rebuild
        known = state.get("inputs")
        inputs = resolved["inputs"]
        if not isinstance(known, dict) or known.keys() != {item["identity"] for item in inputs}:
            return rebuild
        changed = [item for item in inputs if item["sha256"] != known[item["identity"]]]
        if not changed:
            if (
                previous["source_fingerprint"] != resolved["source_fingerprint"]
                or previous["configuration_fingerprint"] != resolved["configuration"]["fingerprint"]
            ):
                return rebuild
            return BuildPlan(False, False)
        # Keep ordinary, newer source edits incremental. A preserved timestamp,
        # changed header, or graph input must never be certified by a no-op.
        published = layout.artifact_manifest.stat().st_mtime_ns
        for item in changed:
            path = Path(item["path"])
            if path.suffix not in (".c", ".s", ".S") or path.stat().st_mtime_ns <= published:
                return rebuild
        return BuildPlan(False, False)
    except OSError:
        return rebuild


def capture(
    layout: BuildLayout, context: SdkContext, resolved: dict[str, Any],
    command: list[str], ninja: str, compiler: Path, environment: dict[str, str],
    previous: Optional[dict[str, Any]],
) -> dict[str, Any]:
    """Capture native evidence before publishing an artifact manifest."""
    graph = _graph(layout, command, ninja, compiler)
    # Avoid two tool launches only if the previous manifest was verified
    # and Ninja's build graph, command log and compiler depfiles are identical.
    state = previous["native_build"] if previous else None
    if state is not None and graph == state["graph"]:
        if previous["source_fingerprint"] != resolved["source_fingerprint"]:
            raise ValueError("Ninja did not rebuild the changed project inputs")
        verify_dependencies(layout, context, state)
        dependencies = state["dependencies"]
    else:
        dependencies = _dependencies(layout, context, ninja, resolved, environment)
    for item in resolved["inputs"]:
        if _digest(Path(item["path"])) != item["sha256"]:
            raise ValueError(f"project input changed during build: {item['identity']}")
    return {
        "graph": graph,
        "inputs": {item["identity"]: item["sha256"] for item in resolved["inputs"]},
        "dependencies": dependencies,
    }
