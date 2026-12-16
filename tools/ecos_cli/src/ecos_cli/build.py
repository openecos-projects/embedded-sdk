"""Project build dispatch for Target/SoC implementations."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional, Union

from . import artifacts
from . import build_state
from . import configuration
from . import dependencies
from . import project_model
from . import toolchain
from .build_contract import BuildLayout
from .file_lock import InvalidLock, LockBusy, exclusive_lock
from .project_metadata import load_project_metadata
from .sdk_context import SdkContext


class BuildError(RuntimeError):
    """Base error for project builds."""


class BuildConfigurationError(BuildError):
    """The project does not describe a buildable hardware selection."""


class BuildToolNotFound(BuildError):
    """A required host build tool is unavailable."""


class BuildCommandError(BuildError):
    """The Target build command failed."""

    def __init__(self, returncode: int) -> None:
        super().__init__(f"Target build failed with exit code {returncode}")
        self.returncode = returncode


class BuildOutputError(BuildError):
    """The Target build did not produce its required firmware outputs."""


def _matches_target_build(
    context: Optional[SdkContext],
    layout: BuildLayout,
    metadata: dict[str, Any],
    cache: dict[str, Path],
) -> bool:
    """Recognize the SDK source directory used by projects without a CMake entry."""
    root = layout.root
    target = cache.get("ECOS_TARGET_DIR")
    if (
        context is None
        or target is None
        or not target.name
        or cache.get("CMAKE_CACHEFILE_DIR") != layout.build_dir
        or metadata["sdk"]["id"] != context.sdk_id
        or metadata["sdk"]["version"] != context.version
        or target != context.resource("components") / "soc" / target.name
        or target.resolve() != target
    ):
        return False

    # Check the SDK's declared CMake entry independently of the cache.
    definition = project_model.describe_target(context, target.name)
    source = Path(definition["build"]["cmake"]).parent
    if source != cache.get("CMAKE_HOME_DIRECTORY") or not source.is_relative_to(target):
        return False

    # Board selection may have changed since this directory was built.
    resolved = configuration.load_resolved_project(root)
    if (
        resolved["project"]["name"] != metadata["name"]
        or Path(resolved["project"]["root"]) != root
        or Path(resolved["sdk"]["root"]) != context.root
    ):
        return False
    if resolved["project"]["target"] == target.name:
        return Path(resolved["build"]["cmake"]).parent == source

    # A subsequent configure can already describe the new board. In that case
    # the last build manifest must independently identify the previous target.
    manifest = artifacts.load_manifest(root, verify=False)
    return (
        manifest["project"]["name"] == metadata["name"]
        and manifest["project"]["target"] == target.name
        and manifest["sdk"]["id"] == context.sdk_id
        and manifest["sdk"]["version"] == context.version
    )


def _recognized_build(
    context: Optional[SdkContext], layout: BuildLayout, metadata: dict[str, Any]
) -> bool:
    root = layout.root
    build_dir = layout.build_dir
    cache_file = layout.cmake_cache
    config = layout.resolved_cmake
    if (
        not build_dir.is_dir()
        or build_dir.resolve() != build_dir
        or not cache_file.is_file()
        or cache_file.resolve() != cache_file
        or config.resolve() != config
    ):
        return False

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
            return False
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
    if paths.get("ECOS_PROJECT_CONFIG") != config:
        return False
    if paths.get("CMAKE_HOME_DIRECTORY") == root:
        # Older project-root builds only recorded the source and config paths.
        return paths.get("CMAKE_CACHEFILE_DIR", build_dir) == build_dir
    return config.is_file() and _matches_target_build(context, layout, metadata, paths)


def clean_project(
    *,
    context: Optional[SdkContext] = None,
    project_root: Optional[Path] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    root = (project_root or Path.cwd()).expanduser().resolve()
    _, metadata = load_project_metadata(root)
    layout = BuildLayout(root)
    build_dir = layout.build_dir
    exists = os.path.lexists(build_dir)
    if exists:
        try:
            recognized = _recognized_build(context, layout, metadata)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            raise BuildConfigurationError(
                f"cannot verify that {build_dir} belongs to this ECOS project: {exc}"
            ) from exc
        if not recognized:
            raise BuildConfigurationError(
                f"refusing to remove an unrecognized build directory: {build_dir}"
            )
        if not dry_run:
            try:
                shutil.rmtree(build_dir)
            except OSError as exc:
                raise BuildOutputError(f"cannot remove {build_dir}: {exc}") from exc
    return {
        "path": str(root),
        "board": metadata.get("board"),
        "target": metadata.get("target"),
        "clean": True,
        "dry_run": dry_run,
        "removed": exists and not dry_run,
        "paths": [str(build_dir)] if exists else [],
        "outputs": {},
    }


def _cmake_path(value: Union[str, Path]) -> str:
    """Return a path safe for use in a CMake cache definition."""
    return str(value).replace("\\", "/")


def _resolve_host_tool(context: SdkContext, item: dict[str, str]) -> str:
    managed = dependencies.managed_host_tool(
        dependencies.host_dependency_root(dependencies.default_host_prefix()),
        item["name"],
    )
    if managed is not None:
        return str(managed)
    found = shutil.which(item["executable"]) or shutil.which(
        f"{item['executable']}.exe"
    )
    if found is None:
        raise BuildToolNotFound(
            f"required build dependency {item['name']} is unavailable; "
            "run 'tools/install.py' to install the SDK dependencies"
        )
    return found


def build_project(
    context: SdkContext,
    *,
    project_root: Optional[Path] = None,
    clean: bool = False,
    json_output: bool = False,
) -> dict[str, Any]:
    root = (project_root or Path.cwd()).expanduser().resolve()
    if clean:
        return clean_project(context=context, project_root=root)
    layout = BuildLayout(root)
    build_dir = layout.build_dir

    if os.path.lexists(build_dir) and (not build_dir.is_dir() or build_dir.resolve() != build_dir):
        raise BuildConfigurationError(f"expected a regular build directory: {build_dir}")

    try:
        configured = configuration.configure_project(context, project_root=root)
        resolved = configuration.load_resolved_project(root)
        firmware_name = artifacts.resolve_firmware_name(
            resolved["configuration"]["values"].get("FIRMWARE_NAME", "")
        )
    except (
        configuration.ConfigurationError, configuration.ProjectModelError,
        artifacts.ArtifactValidationError,
    ) as exc:
        raise BuildConfigurationError(str(exc)) from exc
    target = resolved["project"]["target"]
    board = resolved["project"]["board"]

    host_tools = {
        item["name"]: _resolve_host_tool(context, item)
        for item in dependencies.HOST_TOOL_DEPENDENCIES
    }
    cmake = host_tools["cmake"]
    ninja = host_tools["ninja"]

    target_root = Path(resolved["target"]["root"])
    build_file = Path(resolved["build"]["cmake"])
    toolchain_file = Path(resolved["build"]["toolchain_file"])
    if not build_file.is_file() or not toolchain_file.is_file():
        raise BuildConfigurationError(
            f"Target does not provide CMake build rules: {build_file}"
        )
    environment = os.environ.copy()
    environment["ECOS_SDK_HOME"] = str(context.root)
    host_paths = [
        path
        for path in dependencies.host_dependency_paths(dependencies.default_host_prefix())
        if path.is_dir()
    ]
    if host_paths:
        current_path = environment.get("PATH", "")
        environment["PATH"] = os.pathsep.join(
            value
            for value in ([str(path) for path in host_paths] + [current_path])
            if value
        )

    toolchain_manifest = toolchain.load_manifest()
    requirement = resolved["toolchain"]
    if (
        toolchain_manifest["id"] != requirement["id"]
        or toolchain_manifest["release"] != requirement["release"]
        or (
            requirement["prefix"] is not None
            and toolchain_manifest["tool_prefix"] != requirement["prefix"]
        )
        or (
            requirement["triple"] is not None
            and toolchain_manifest["target_triplet"] != requirement["triple"]
        )
    ):
        raise BuildConfigurationError(
            "the CLI toolchain manifest does not match the resolved project: "
            f"expected {requirement['id']} {requirement['release']}"
        )
    host = toolchain.detect_host()
    toolchain_prefix = toolchain.default_prefix()
    legacy_roots = (toolchain.legacy_prefix(),)
    if context.kind == "release":
        legacy_roots += (context.root,)
    status = toolchain.compatible_installation_status(
        toolchain_manifest, toolchain_prefix, host, legacy_roots=legacy_roots
    )
    if status["state"] != "installed":
        raise BuildConfigurationError(
            "the SDK toolchain is not installed or is invalid "
            f"(state: {status['state']}, path: {status.get('root', toolchain_prefix)}); "
            "run 'ecos toolchain install' first"
        )
    toolchain_root = Path(status["active_root"])
    compiler = toolchain.compiler_path(toolchain_root, toolchain_manifest, host)
    if not compiler.is_file():
        raise BuildConfigurationError(
            f"active SDK toolchain compiler does not exist: {compiler}"
        )

    project_config = layout.resolved_cmake
    configure_command = [
        cmake,
        "-S",
        str(build_file.parent),
        "-B",
        str(build_dir),
        "-G",
        "Ninja",
        f"-DCMAKE_MAKE_PROGRAM={_cmake_path(ninja)}",
        f"-DCMAKE_TOOLCHAIN_FILE={_cmake_path(toolchain_file)}",
        f"-DECOS_TOOLCHAIN_ROOT={_cmake_path(toolchain_root)}",
        f"-DECOS_TARGET_DIR={_cmake_path(target_root)}",
        f"-DECOS_PROJECT_CONFIG={_cmake_path(project_config)}",
        f"-DFIRMWARE_NAME={firmware_name}",
        "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
    ]
    try:
        with exclusive_lock(root / ".ecos/.build.lock", transient=True):
            artifact_manifest = _build_native(
                context, layout, resolved, configure_command, ninja, compiler, environment,
                firmware_name, json_output,
            )
    except (LockBusy, InvalidLock) as exc:
        raise BuildConfigurationError(f"cannot acquire project build lock: {exc}") from exc
    except (artifacts.ArtifactError, OSError, ValueError) as exc:
        raise BuildOutputError(str(exc)) from exc
    outputs = {
        name: str(root / item["path"])
        for name, item in artifact_manifest["files"].items()
    }
    outputs["artifacts"] = artifact_manifest["manifest"]
    return {
        "path": str(root),
        "board": board,
        "target": target,
        "clean": clean,
        "host_tools": host_tools,
        "outputs": outputs,
        "source_fingerprint": resolved["source_fingerprint"],
        "configuration_fingerprint": resolved["configuration"]["fingerprint"],
        "reconfigured": configured.data["changed"],
    }


def _build_native(
    context: SdkContext, layout: BuildLayout, resolved: dict[str, Any],
    configure_command: list[str], ninja: str, compiler: Path, environment: dict[str, str],
    firmware_name: str, json_output: bool,
) -> dict[str, Any]:
    root = layout.root
    build_dir = layout.build_dir
    try:
        previous = artifacts.load_manifest(root, context=context)
    except (artifacts.ArtifactError, OSError):
        previous = None
    plan = build_state.plan(layout, resolved, configure_command, ninja, compiler, previous)
    build_command = [configure_command[0], "--build", str(build_dir), "--parallel"]
    if plan.clean_first:
        # Never pass a clean target to a build tree we cannot identify.
        clean_project(context=context, project_root=root, dry_run=True)
        build_command.append("--clean-first")
    # Keep a failed or interrupted native build ineligible for info/flash
    # even when its partial writes happened to leave the old outputs intact.
    pending = layout.incomplete_build
    pending.mkdir(parents=True, exist_ok=True)
    if pending.resolve() != pending or any(pending.iterdir()):
        raise BuildConfigurationError(f"invalid build marker: {pending}")
    commands = [configure_command, build_command] if plan.configure else [build_command]
    for command in commands:
        result = subprocess.run(
            command, cwd=root, env=environment, check=False,
            **({"stdout": 2} if json_output else {}),
        )
        if result.returncode != 0:
            raise BuildCommandError(result.returncode)

    state = build_state.capture(
        layout, context, resolved, configure_command, ninja, compiler, environment,
        previous if not plan.configure else None,
    )
    manifest = artifacts.create_manifest(
        root, resolved, firmware_name=firmware_name, native_build=state
    )
    pending.rmdir()
    return manifest
