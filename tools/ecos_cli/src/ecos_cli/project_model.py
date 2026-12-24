"""Resolve an ECOS project into one validated, deterministic build model."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from . import project_metadata
from . import selection
from . import toolchain as toolchain_support
from .build_contract import MODEL_SCHEMA_VERSION, BuildLayout
from .hardware_model import (
    CapabilityMismatchError,
    _display_resource,
    _resolve_board,
    _resolve_target,
    _soft_spi_resource,
)
from .project_inputs import ProjectInputs as _Inputs, path_list as _path_list
from .component_graph import (
    Candidates as _ComponentCandidates,
    Component,
    ComponentResolutionError,
    iter_components,
)
from .manifests import (
    ManifestValidationError,
    ProjectModelError,
    check_keys as _check_keys,
    read_manifest as _read_manifest,
    string as _string,
    string_list as _string_list,
)
from .sdk_context import SdkContext
from .selection import HardwareCatalog


COMPONENT_RESOURCE_NAMES = ("components", "hal", "drivers", "devices", "boards")


class ToolchainResolutionError(ProjectModelError):
    """The Target toolchain declaration conflicts with the selected SDK."""


def _resolve_example(root: Path, expected_name: str, inputs: _Inputs) -> dict[str, Any]:
    path = root / "ecos-example.yml"
    value = _read_manifest(path, "Example")
    _check_keys(
        value,
        {"schema", "name", "sources", "include_dirs", "defines", "requires", "components", "unsupported_boards"},
        kind="Example",
        path=path,
    )
    if value.get("schema") != 1:
        raise ManifestValidationError(f"unsupported Example schema in {path}")
    name = _string(value.get("name"), "Example.name", path)
    if name != expected_name:
        raise ManifestValidationError(
            f"project Example is {expected_name!r}, but {path} declares {name!r}"
        )
    sources = _path_list(root, value.get("sources"), "Example.sources", path)
    if not sources:
        raise ManifestValidationError(f"Example.sources must not be empty in {path}")
    include_dirs = _path_list(
        root,
        value.get("include_dirs", ["."]),
        "Example.include_dirs",
        path,
        directories=True,
    )
    requires = _string_list(value.get("requires"), "Example.requires", path)
    components = _string_list(value.get("components"), "Example.components", path)
    defines = _string_list(value.get("defines"), "Example.defines", path)
    unsupported_boards = _string_list(
        value.get("unsupported_boards"), "Example.unsupported_boards", path
    )
    for item in [*requires, *components]:
        selection.validate_selection("Example dependency", item)
    for item in unsupported_boards:
        selection.validate_selection("Example unsupported Board", item)
    inputs.add(path)
    for item in sources:
        inputs.add(item)
    for item in include_dirs:
        inputs.add_include_directory(item)
    return {
        "name": name,
        "manifest": str(path),
        "sources": [str(item) for item in sources],
        "include_dirs": [str(item) for item in include_dirs],
        "defines": defines,
        "requires": requires,
        "components": components,
        "unsupported_boards": unsupported_boards,
    }


def _resolve_toolchain_requirement(
    context: SdkContext, target: dict[str, Any]
) -> dict[str, Any]:
    sdk_toolchain = context.manifest["toolchain"]
    target_toolchain = target["toolchain"]
    try:
        manifest = toolchain_support.load_manifest()
    except toolchain_support.ManifestError as exc:
        raise ToolchainResolutionError(str(exc)) from exc
    if (
        manifest["id"] != sdk_toolchain["id"]
        or manifest["release"] != sdk_toolchain["release"]
    ):
        raise ToolchainResolutionError(
            "SDK toolchain pin does not match the CLI toolchain manifest: "
            f"expected {sdk_toolchain['id']} {sdk_toolchain['release']}"
        )
    declared_id = target_toolchain.get("id")
    declared_release = target_toolchain.get("release")
    if declared_id is not None and declared_id != sdk_toolchain["id"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires toolchain {declared_id!r}, "
            f"but SDK {context.version} pins {sdk_toolchain['id']!r}"
        )
    if declared_release is not None and declared_release != sdk_toolchain["release"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires toolchain release "
            f"{declared_release!r}, but SDK {context.version} pins "
            f"{sdk_toolchain['release']!r}"
        )
    declared_prefix = target_toolchain.get("prefix")
    if declared_prefix is not None and declared_prefix != manifest["tool_prefix"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires tool prefix {declared_prefix!r}, "
            f"but the SDK toolchain provides {manifest['tool_prefix']!r}"
        )
    declared_triple = target_toolchain.get("triple")
    if declared_triple is not None and declared_triple != manifest["target_triplet"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires target triple {declared_triple!r}, "
            f"but the SDK toolchain provides {manifest['target_triplet']!r}"
        )
    cpu = target["cpu"]
    supported = any(
        item.get("isa") == cpu["march"] and item.get("abi") == cpu["abi"]
        for item in manifest.get("targets", [])
        if isinstance(item, dict)
    )
    if not supported:
        raise ToolchainResolutionError(
            f"SDK toolchain {manifest['id']!r} does not declare support for "
            f"{cpu['march']}/{cpu['abi']}"
        )
    return {
        "id": sdk_toolchain["id"],
        "release": sdk_toolchain["release"],
        "provider": manifest.get("provider"),
        "package_version": manifest.get("package_version"),
        "prefix": manifest["tool_prefix"],
        "triple": manifest["target_triplet"],
        "compiler": manifest["compiler"],
        "cmake_file": target["build"]["toolchain_file"],
    }


def _component_roots(context: SdkContext) -> Iterable[Path]:
    for name in COMPONENT_RESOURCE_NAMES:
        if name not in context.manifest["layout"]:
            continue
        if name == "boards":
            yield from context.board_roots()
        else:
            yield context.resource(name)


def _component_candidates(context: SdkContext) -> _ComponentCandidates:
    candidates: _ComponentCandidates = {}
    for resource_root in _component_roots(context):
        for path in sorted(resource_root.rglob("ecos-component.yml")):
            value = _read_manifest(path, "Component")
            component_id = value.get("id")
            if isinstance(component_id, str) and component_id:
                candidates.setdefault(component_id, []).append((path.resolve(), value))
    return candidates


def component_discovery(context: SdkContext) -> Callable[[], _ComponentCandidates]:
    """Share lazy discovery within one command, keeping each graph's checks independent."""

    @cache
    def get_candidates() -> _ComponentCandidates:
        return _component_candidates(context)

    return get_candidates


def _resolve_component_inputs(
    context: SdkContext, component: Component, inputs: _Inputs
) -> dict[str, Any]:
    """Validate and fingerprint this component's files for the current graph."""
    path, value = component.path, component.manifest
    root = path.parent
    resolved_boundary = (
        inputs.user_bsp_root
        if path.is_relative_to(context.user_bsp_root)
        else inputs.sdk_root
    )
    sources = _path_list(
        root,
        value.get("sources"),
        "Component.sources",
        path,
        resolved_boundary=resolved_boundary,
    )
    include_dirs = _path_list(
        root,
        value.get("include_dirs"),
        "Component.include_dirs",
        path,
        resolved_boundary=resolved_boundary,
        directories=True,
    )
    inputs.add(path)
    # _path_list has just canonicalized and checked these component paths.
    for source in sources:
        inputs.add_resolved(source)
    for include_dir in include_dirs:
        inputs.add_include_directory(include_dir, canonical=True)
    return {
        "id": component.id,
        "name": component.name,
        "cmake_target": component.cmake_target,
        "manifest": str(path),
        "sources": [str(item) for item in sources],
        "include_dirs": [str(item) for item in include_dirs],
        "defines": _string_list(value.get("defines"), "Component.defines", path),
        "dependencies": component.dependencies,
        "private_dependencies": component.private_dependencies,
        "requires": component.requires,
    }


def _resolve_components(
    context: SdkContext,
    requested: Iterable[str],
    inputs: _Inputs,
    *,
    get_candidates: Optional[Callable[[], _ComponentCandidates]] = None,
) -> list[dict[str, Any]]:
    requested_list = list(requested)
    if not requested_list:
        return []
    candidates = get_candidates() if get_candidates is not None else _component_candidates(context)
    return [
        _resolve_component_inputs(context, component, inputs)
        for component in iter_components(candidates, requested_list)
    ]


def validate_example_source(
    context: SdkContext,
    example_root: Path,
    expected_name: str,
    *,
    get_candidates: Optional[Callable[[], _ComponentCandidates]] = None,
) -> dict[str, Any]:
    """Validate a source Example and its Component graph before project creation."""

    root = example_root.resolve()
    inputs = _Inputs(root, context.root, context.user_bsp_root)
    example = _resolve_example(root, expected_name, inputs)
    component_roots = list(
        dict.fromkeys(
            [
                *context.manifest.get("build", {}).get("core_components", []),
                *example["components"],
            ]
        )
    )
    components = _resolve_components(
        context, component_roots, inputs, get_candidates=get_candidates
    )
    return {
        "example": example,
        "components": components,
        "inputs": inputs.values(),
    }


def _available_requirements(target: dict[str, Any], board: Optional[dict[str, Any]]) -> set[str]:
    available = set(target["capabilities"])
    if board is not None:
        available.update(board["resources"])
    return available


def list_examples(
    context: SdkContext, *, example_name: Optional[str] = None
) -> dict[str, Any]:
    """Return the Board catalog and compatibility for all Examples or one name."""

    if example_name is not None:
        example_name = project_metadata.normalize_example_name(example_name)

    examples_root = context.resource("examples").resolve()
    discovered: dict[str, Path] = {}
    for manifest_path in sorted(examples_root.rglob("ecos-example.yml")):
        value = _read_manifest(manifest_path, "Example")
        name = _string(value.get("name"), "Example.name", manifest_path)
        assert name is not None
        try:
            project_metadata.normalize_example_name(name)
        except selection.InvalidProjectArgument as exc:
            raise ManifestValidationError(
                f"Example.name is invalid in {manifest_path}: {exc}"
            ) from exc
        previous = discovered.get(name)
        if previous is not None:
            locations = ", ".join(
                str(path) for path in sorted((previous, manifest_path))
            )
            raise project_metadata.ExampleAmbiguous(
                f"SDK Example name is ambiguous: {name} ({locations})"
            )
        discovered[name] = manifest_path.parent.resolve()

    # Keep global name validation, but only resolve the requested component graphs.
    if example_name is not None:
        if example_name not in discovered:
            raise project_metadata.ExampleNotFound(f"SDK Example does not exist: {example_name}")
        discovered = {example_name: discovered[example_name]}

    catalog_inputs = _Inputs(examples_root, context.root, context.user_bsp_root)
    targets: dict[str, dict[str, Any]] = {}
    boards: list[dict[str, Any]] = []
    board_ids: set[str] = set()
    catalog = HardwareCatalog(context)
    for manifest_path in catalog.paths:
        value = catalog.read_board(manifest_path)
        if value.get("schema") != 2:
            continue
        target_id = _string(value.get("target"), "Board.target", manifest_path)
        assert target_id is not None
        target_manifest = (
            context.resource("components") / "soc" / target_id / "ecos-soc.yml"
        )
        if not target_manifest.is_file():
            continue
        board_id = _string(value.get("id"), "Board.id", manifest_path)
        assert board_id is not None
        if board_id in board_ids:
            raise selection.BoardManifestError(
                f"Board ID is ambiguous in the SDK: {board_id}"
            )
        board_ids.add(board_id)
        target = targets.get(target_id)
        if target is None:
            target = _resolve_target(catalog, target_id, catalog_inputs)
            targets[target_id] = target
        board = _resolve_board(catalog, board_id, target_id, catalog_inputs)
        if board["arch"] is not None and board["arch"] != target["arch"]:
            raise CapabilityMismatchError(
                f"Board {board_id!r} uses architecture {board['arch']!r}, "
                f"but Target {target_id!r} uses {target['arch']!r}"
            )
        if board["flash"] is not None:
            flash_artifact = board["flash"].get("artifact", "bin")
            if flash_artifact not in target["build"]["outputs"]:
                raise ManifestValidationError(
                    f"Board {board_id!r} requires flash artifact "
                    f"{flash_artifact!r}, but Target {target_id!r} does not produce it"
                )
        aliases = _string_list(value.get("aliases"), "Board.aliases", manifest_path)
        boards.append(
            {
                "id": board_id,
                "name": board["name"],
                "aliases": aliases,
                "target": target_id,
                "components": board["components"],
                "resources": sorted(board["resources"]),
            }
        )
    boards.sort(key=lambda item: item["id"])

    core_components = list(
        context.manifest.get("build", {}).get("core_components", [])
    )

    get_candidates = component_discovery(context)
    examples: list[dict[str, Any]] = []
    for name, example_root in sorted(discovered.items()):
        validated = validate_example_source(
            context, example_root, name, get_candidates=get_candidates
        )
        example = validated["example"]
        effective_requirements = set(example["requires"])
        for component in validated["components"]:
            effective_requirements.update(component["requires"])

        supported_boards: list[str] = []
        # The three roots are invariant for this example. Each graph still
        # validates, scans and hashes every input independently.
        board_inputs = _Inputs(example_root, context.root, context.user_bsp_root)
        for board in boards:
            component_roots = list(
                dict.fromkeys(
                    [
                        *core_components,
                        *example["components"],
                        *board["components"],
                    ]
                )
            )
            components = _resolve_components(
                context,
                component_roots,
                board_inputs,
                get_candidates=get_candidates,
            )
            requested = set(example["requires"])
            for component in components:
                requested.update(component["requires"])
            target = targets[board["target"]]
            if (
                requested.issubset(_available_requirements(target, board))
                and board["id"] not in example["unsupported_boards"]
            ):
                supported_boards.append(board["id"])

        examples.append(
            {
                "name": name,
                "path": example_root.relative_to(examples_root).as_posix(),
                "components": list(example["components"]),
                "requires": sorted(effective_requirements),
                "supported_boards": supported_boards,
            }
        )

    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "boards": [
            {
                "id": board["id"],
                "name": board["name"],
                "aliases": board["aliases"],
                "target": board["target"],
            }
            for board in boards
        ],
        "examples": examples,
    }


def describe_board(context: SdkContext, requested: str) -> dict[str, Any]:
    catalog = HardwareCatalog(context)
    board_id, target_id = catalog.resolve_board(requested)
    return _describe_board(context, board_id, target_id, catalog)


def _describe_board(
    context: SdkContext, board_id: str, target_id: str, catalog: HardwareCatalog
) -> dict[str, Any]:
    inputs = _Inputs(context.root, context.root, context.user_bsp_root)
    target = _resolve_target(catalog, target_id, inputs)
    board = _resolve_board(catalog, board_id, target_id, inputs)
    if board["arch"] is not None and board["arch"] != target["arch"]:
        raise CapabilityMismatchError(
            f"Board {board_id!r} uses architecture {board['arch']!r}, "
            f"but Target {target_id!r} uses {target['arch']!r}"
        )
    aliases = _string_list(
        catalog.read_board(Path(board["manifest"])).get("aliases"),
        "Board.aliases",
        Path(board["manifest"]),
    )
    return {
        "id": board_id,
        "name": board["name"],
        "aliases": aliases,
        "target": target_id,
        "arch": target["arch"],
        "cpu": target["cpu"],
        "default_profile": board["default_profile"],
        "profiles": board["profile_names"],
        "components": board["components"],
        "resources": board["resources"],
        "capabilities": sorted(set(target["capabilities"]) | set(board["resources"])),
        "flash": board["flash"],
        "monitor": board["monitor"],
        "debug": board["debug"] or target["debug"],
    }


def list_boards(context: SdkContext) -> dict[str, Any]:
    boards = []
    catalog = HardwareCatalog(context)
    for path in catalog.paths:
        value = catalog.read_board(path)
        if value.get("schema") != 2:
            continue
        board_id = _string(value.get("id"), "Board.id", path)
        assert board_id is not None
        board_id, target_id = catalog.resolve_board(board_id)
        board = _describe_board(context, board_id, target_id, catalog)
        boards.append(
            {key: board[key] for key in (
                "id", "name", "aliases", "target", "arch", "default_profile",
                "profiles", "capabilities",
            )}
        )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "boards": boards,
    }


def describe_target(context: SdkContext, target_id: str) -> dict[str, Any]:
    target = _resolve_target(
        HardwareCatalog(context), target_id,
        _Inputs(context.root, context.root, context.user_bsp_root),
    )
    return {
        key: target[key] for key in (
            "id", "name", "arch", "cpu", "toolchain", "memory", "capabilities", "build", "debug",
        )
    }


def list_targets(context: SdkContext) -> dict[str, Any]:
    targets = []
    for path in sorted((context.resource("components") / "soc").glob("*/ecos-soc.yml")):
        target_id = path.parent.name
        target = describe_target(context, target_id)
        targets.append(
            {key: target[key] for key in (
                "id", "name", "arch", "cpu", "capabilities",
            )}
        )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "targets": targets,
    }


def describe_component(context: SdkContext, component_id: str) -> dict[str, Any]:
    components = _resolve_components(
        context, [component_id], _Inputs(context.root, context.root, context.user_bsp_root)
    )
    return next(item for item in components if item["id"] == component_id)


def list_components(context: SdkContext) -> dict[str, Any]:
    candidates = _component_candidates(context)
    components = _resolve_components(
        context,
        sorted(candidates),
        _Inputs(context.root, context.root, context.user_bsp_root),
        get_candidates=lambda: candidates,
    )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "components": [
            {key: item[key] for key in (
                "id", "name", "cmake_target", "dependencies",
                "private_dependencies", "requires",
            )}
            for item in sorted(components, key=lambda entry: entry["id"])
        ],
    }


def _list_component_resource(
    context: SdkContext, resource_name: str
) -> dict[str, Any]:
    resource_root = context.resource(resource_name).resolve()
    candidates = _component_candidates(context)
    requested = sorted(
        component_id
        for component_id, matches in candidates.items()
        if any(path.is_relative_to(resource_root) for path, _ in matches)
    )
    resolved = _resolve_components(
        context,
        requested,
        _Inputs(context.root, context.root, context.user_bsp_root),
        get_candidates=lambda: candidates,
    )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        resource_name: [
            {key: item[key] for key in (
                "id", "name", "cmake_target", "dependencies",
                "private_dependencies", "requires",
            )}
            for item in sorted(resolved, key=lambda entry: entry["id"])
            if Path(item["manifest"]).is_relative_to(resource_root)
        ],
    }


def _describe_component_resource(
    context: SdkContext, resource_name: str, component_id: str
) -> dict[str, Any]:
    item = describe_component(context, component_id)
    if not Path(item["manifest"]).is_relative_to(context.resource(resource_name).resolve()):
        singular = resource_name[:-1].capitalize()
        raise ComponentResolutionError(f"SDK {singular} does not exist: {component_id}")
    return item


def list_drivers(context: SdkContext) -> dict[str, Any]:
    return _list_component_resource(context, "drivers")


def describe_driver(context: SdkContext, driver_id: str) -> dict[str, Any]:
    return _describe_component_resource(context, "drivers", driver_id)


def list_devices(context: SdkContext) -> dict[str, Any]:
    return _list_component_resource(context, "devices")


def describe_device(context: SdkContext, device_id: str) -> dict[str, Any]:
    return _describe_component_resource(context, "devices", device_id)


def resolve_project(
    context: SdkContext,
    *,
    project_root: Optional[Path] = None,
    metadata_override: Optional[dict[str, Any]] = None,
    example_source: Optional[Path] = None,
    get_candidates: Optional[Callable[[], _ComponentCandidates]] = None,
    catalog: Optional[HardwareCatalog] = None,
) -> dict[str, Any]:
    """Resolve all project inputs without writing or invoking external tools."""

    root = (example_source or project_root or Path.cwd()).expanduser().resolve()
    if example_source is not None:
        if metadata_override is None:
            raise ManifestValidationError("Example preview requires project metadata")
        metadata_path = root / "ecos-example.yml"
        metadata = dict(metadata_override)
    else:
        metadata_path, current_metadata = project_metadata.load_project_metadata(root)
        metadata = dict(metadata_override) if metadata_override is not None else current_metadata
    project_name = metadata.get("name")
    if not isinstance(project_name, str):
        raise ManifestValidationError("project name must be a string")
    project_metadata.validate_project_name(project_name)
    inputs = _Inputs(root, context.root, context.user_bsp_root)
    inputs.add(metadata_path)
    sdk_manifest_path = context.root / "tools" / "sdk-manifest.json"
    if sdk_manifest_path.is_file():
        inputs.add(sdk_manifest_path)
    toolchain_manifest_path = (
        context.resource("cli")
        / "ecos_cli"
        / "resources"
        / "toolchains"
        / toolchain_support.MANIFEST_NAME
    )
    if toolchain_manifest_path.is_file():
        inputs.add(toolchain_manifest_path)

    sdk = metadata["sdk"]
    if sdk.get("id") != context.sdk_id or sdk.get("version") != context.version:
        raise ManifestValidationError(
            "project SDK identity does not match the selected SDK: "
            f"expected {sdk.get('id')} {sdk.get('version')}, "
            f"got {context.sdk_id} {context.version}"
        )
    target_id = metadata.get("target")
    if not isinstance(target_id, str) or not target_id:
        raise ManifestValidationError(
            "project has no Target; run 'ecos project set-board BOARD' or "
            "'ecos project set-target TARGET'"
        )
    if catalog is None:
        catalog = HardwareCatalog(context)
    elif catalog.context is not context:
        raise ValueError("hardware catalog belongs to a different SDK context")
    target = _resolve_target(catalog, target_id, inputs)
    toolchain_requirement = _resolve_toolchain_requirement(context, target)

    board_value = metadata.get("board")
    board = None
    if board_value is not None:
        if not isinstance(board_value, str) or not board_value:
            raise ManifestValidationError("project Board must be a non-empty string or null")
        board = _resolve_board(catalog, board_value, target_id, inputs)
        board_arch = board.get("arch")
        if board_arch is not None and board_arch != target["arch"]:
            raise CapabilityMismatchError(
                f"Board {board['id']!r} uses architecture {board_arch!r}, "
                f"but Target {target_id!r} uses {target['arch']!r}"
            )

    example_name = metadata.get("example")
    if not isinstance(example_name, str) or not example_name:
        raise ManifestValidationError("project Example must be a non-empty string")
    example = _resolve_example(root, example_name, inputs)
    if board is not None and board["id"] in example["unsupported_boards"]:
        raise CapabilityMismatchError(
            f"Example {example_name!r} does not support Board {board['id']!r}",
            excluded=True,
        )
    requested_components = list(
        context.manifest.get("build", {}).get("core_components", [])
    )
    requested_components.extend(example["components"])
    if board is not None:
        requested_components.extend(board["components"])
    component_roots = list(dict.fromkeys(requested_components))
    # A staged copy inside a discovery root can introduce additional component manifests.
    if get_candidates is not None and example_source is None and component_roots:
        if any(root.is_relative_to(path.resolve()) for path in _component_roots(context)):
            get_candidates = None
    components = _resolve_components(
        context, component_roots, inputs, get_candidates=get_candidates
    )

    requested_capabilities = set(example["requires"])
    for component in components:
        requested_capabilities.update(component["requires"])
    available_capabilities = _available_requirements(target, board)
    missing = sorted(requested_capabilities.difference(available_capabilities))
    if missing:
        selected = board["id"] if board else target_id
        raise CapabilityMismatchError(
            f"{selected} cannot satisfy required capabilities: {', '.join(missing)}",
            missing=tuple(missing),
        )

    target_core_sources = list(target["build"]["sources"])
    target_capability_sources: list[str] = []
    target_includes = list(target["build"]["include_dirs"])
    target_capability_includes: list[str] = []
    for capability in sorted(requested_capabilities):
        target_capability_sources.extend(
            target["build"]["capability_sources"].get(capability, [])
        )
        target_capability_includes.extend(
            target["build"]["capability_include_dirs"].get(capability, [])
        )
    target_core_sources = list(dict.fromkeys(target_core_sources))
    target_capability_sources = list(dict.fromkeys(target_capability_sources))
    target_sources = [*target_core_sources, *target_capability_sources]
    target_includes = list(dict.fromkeys(target_includes))
    target_capability_includes = list(dict.fromkeys(target_capability_includes))
    for source in target_sources:
        inputs.add(Path(source))

    profile = metadata.get("profile")
    if profile is not None:
        if not isinstance(profile, str):
            raise ManifestValidationError("project profile must be a string or null")
        selection.validate_selection("profile", profile)
    elif board is not None:
        profile = board["default_profile"]
    if board is not None and profile is not None:
        profile_names = board["profile_names"]
        if profile_names and profile not in profile_names:
            raise ManifestValidationError(
                f"profile {profile!r} is not supported by Board {board['id']!r}; "
                f"choose one of: {', '.join(profile_names)}"
            )

    selected_cmake = root / "CMakeLists.txt"
    if selected_cmake.is_file():
        inputs.add(selected_cmake)
    else:
        selected_cmake = Path(target["build"]["cmake"])

    if board is not None and board.get("flash") is not None:
        flash_artifact = board["flash"].get("artifact", "bin")
        if flash_artifact not in target["build"]["outputs"]:
            raise ManifestValidationError(
                f"Board {board['id']!r} requires flash artifact {flash_artifact!r}, "
                f"but Target {target_id!r} does not produce it"
            )

    kconfig_paths: list[str] = []
    if board is not None:
        kconfig_paths.extend(board["kconfig"])
    kconfig_paths.extend(target["build"]["kconfig"])
    common_kconfig = context.manifest.get("build", {}).get("kconfig")
    if common_kconfig is not None:
        kconfig_paths.append(str((context.root / common_kconfig).resolve()))
    for path_value in kconfig_paths:
        inputs.add(Path(path_value))
    user_config = BuildLayout(root).user_config
    if user_config.is_file():
        inputs.add(user_config)

    resolved_inputs = inputs.values()
    source_fingerprint = inputs.fingerprint()
    return {
        "schema_version": MODEL_SCHEMA_VERSION,
        "source_fingerprint": source_fingerprint,
        "project": {
            "root": str(root),
            "metadata": str(metadata_path),
            "name": project_name,
            "example": example_name,
            "board": board["id"] if board else None,
            "target": target_id,
            "profile": profile,
        },
        "sdk": {
            "root": str(context.root.resolve()),
            "id": context.sdk_id,
            "version": context.version,
            "kind": context.kind,
        },
        "example": example,
        "board": board,
        "target": target,
        "toolchain": toolchain_requirement,
        "components": components,
        "component_roots": component_roots,
        "requirements": {
            "requested": sorted(requested_capabilities),
            "available": sorted(available_capabilities),
        },
        "build": {
            "application_sources": example["sources"],
            "application_include_dirs": example["include_dirs"],
            "application_defines": example["defines"],
            "target_sources": target_core_sources,
            "target_capability_sources": target_capability_sources,
            "target_include_dirs": target_includes,
            "target_capability_include_dirs": target_capability_includes,
            "linker_script": target["build"]["linker_script"],
            "cmake": str(selected_cmake.resolve()),
            "toolchain_file": target["build"]["toolchain_file"],
            "outputs": target["build"]["outputs"],
        },
        "kconfig": {
            "sources": kconfig_paths,
            "user_config": str(user_config) if user_config.is_file() else None,
        },
        "inputs": resolved_inputs,
    }
