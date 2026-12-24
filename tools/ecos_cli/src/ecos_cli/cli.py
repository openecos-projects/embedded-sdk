"""Command-line entry point for the ECOS Embedded SDK."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional, Sequence

from . import __version__, toolchain as toolchain
from .cli_common import (
    CONTRACT_VERSION as CONTRACT_VERSION,
    EcosArgumentParser as EcosArgumentParser,
    ExitCode,
    UsageError,
    emit_error,
    emit_json as emit_json,
    envelope as envelope,
    requested_output_format,
    subcommand_name,
    usage_error,
)
from .cli_device import run_flash, run_monitor
from .cli_inspect import run_completion, run_resource, run_schema
from .cli_project import create_project_parser as create_project_parser, run_project
from .cli_sdk import create_sdk_parser as create_sdk_parser, run_sdk
from .cli_toolchain import create_toolchain_parser as create_toolchain_parser, run_toolchain
from .cli_workflow import (
    run_build,
    run_clean,
    run_configure,
    run_doctor,
    run_menuconfig,
    run_validate,
)
from .diagnostics import diagnostic as diagnostic
from .sdk_resolver import SdkResolutionError, SdkResolver


_RESOURCE_COMMANDS = {"board", "target", "component", "driver", "device"}
_PROJECT_COMMANDS = {
    "project": run_project,
    "validate": run_validate,
    "configure": run_configure,
    "menuconfig": run_menuconfig,
    "build": run_build,
    "clean": run_clean,
    "doctor": run_doctor,
    "flash": run_flash,
    "monitor": run_monitor,
}


def print_help() -> None:
    print("ECOS Embedded SDK Command-Line Tool")
    print()
    print("Usage: ecos [--sdk NAME|VERSION|PATH] <command> [options]")
    print()
    print("Python commands:")
    print("  sdk available                    List published SDK releases")
    print("  sdk install VERSION              Install a verified release alongside existing SDKs")
    print("  sdk update                       Check for or install a newer SDK")
    print("  self update                      Update the managed host CLI")
    print("  sdk register PATH                Register an SDK checkout or installation")
    print("  sdk list                         List registered SDK versions")
    print("  sdk current                      Show the SDK selected by fixed priority")
    print("  sdk use NAME                     Set the globally active SDK")
    print("  sdk pin NAME                     Pin an SDK to the current project")
    print("  sdk unregister NAME              Remove an SDK registration")
    print("  sdk uninstall NAME               Remove a verified release installation")
    print("  sdk doctor                       Validate registered SDK paths")
    print("  board list|describe              Inspect Board resources and profiles")
    print("  target list|describe             Inspect Target ISA and capabilities")
    print("  component list|describe          Inspect Component dependencies")
    print("  driver list|describe             Inspect public Driver dependencies")
    print("  device list|describe             Inspect Device Driver bus dependencies")
    print("  schema list|describe|validate    Inspect and check manifest schemas")
    print("  project list                     List SDK examples and compatible Boards")
    print("  project explain EXAMPLE --board ID  Explain Example/Board compatibility")
    print("  project create EXAMPLE           Create a project from an SDK example")
    print("  project migrate [SELECTOR]       Preview, migrate or roll back a project SDK")
    print("  project info                     Inspect the selected project state")
    print("  project set-board BOARD          Select a Board and its mapped Target")
    print("  project set-target TARGET        Select a Target and clear the Board")
    print("  project set-profile PROFILE      Select a Board configuration profile")
    print("  validate                          Validate project manifests and capabilities")
    print("  configure                         Generate CMake and Kconfig project state")
    print("  menuconfig                        Interactively configure the current project")
    print("  build                             Build the selected project Target")
    print("  clean                             Remove recognized project build outputs")
    print("  doctor                            Inspect project and host readiness")
    print("  flash                             Flash the validated firmware artifact")
    print("  monitor                           Monitor and assert Board serial output")
    print("  toolchain detect                  Detect host and select the pinned asset")
    print("  toolchain status                  Inspect the current toolchain installation")
    print("  toolchain install                 Download or import the pinned toolchain")
    print("  completion <shell>                Generate shell completion")
    print()
    print("Use 'ecos <command> --help' for command options.")


def _global_arguments(arguments: list[str]) -> tuple[Optional[str], list[str]]:
    sdk_selector: Optional[str] = None
    remaining = list(arguments)
    while remaining and (
        remaining[0] == "--sdk" or remaining[0].startswith("--sdk=")
    ):
        option = remaining.pop(0)
        if option == "--sdk":
            if not remaining:
                raise UsageError("argument --sdk: expected one argument")
            sdk_selector = remaining.pop(0)
        elif option.startswith("--sdk="):
            sdk_selector = option.split("=", 1)[1]
            if not sdk_selector:
                raise UsageError("argument --sdk: expected one argument")
    return sdk_selector, remaining


def _project_hint(arguments: Sequence[str]) -> Optional[Path]:
    values = list(arguments)
    for index, value in enumerate(values):
        if value == "--project" and index + 1 < len(values):
            return Path(values[index + 1])
        if value.startswith("--project="):
            selected = value.split("=", 1)[1]
            if selected:
                return Path(selected)
    return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        sdk_selector, arguments = _global_arguments(arguments)
    except UsageError as exc:
        return usage_error("global", arguments, exc)
    if not arguments or arguments[0] in {"help", "-h", "--help"}:
        print_help()
        return int(ExitCode.OK)
    if arguments[0] in {"-V", "--version"}:
        print(f"ecos {__version__}")
        return int(ExitCode.OK)
    command, command_args = arguments[0], arguments[1:]
    if command == "sdk":
        return run_sdk(command_args, global_sdk=sdk_selector)
    if command == "self":
        from .cli_sdk import run_self

        return run_self(command_args)
    if command == "project" and command_args[:1] == ["migrate"]:
        # A stale project pin must not prevent selecting a valid migration target.
        from .cli_project import run_migrate

        return run_migrate(command_args[1:], global_sdk=sdk_selector)
    if command == "completion":
        return run_completion(command_args)
    if command == "schema" and sdk_selector is None:
        return run_schema(command_args)

    if (
        command not in _PROJECT_COMMANDS
        and command not in _RESOURCE_COMMANDS
        and command not in {"toolchain", "schema"}
    ):
        return emit_error(
            command, requested_output_format(command_args), "ECOS_USAGE_UNKNOWN_COMMAND",
            f"unknown command: {command}", ExitCode.USAGE,
            suggestion="Run 'ecos --help' to list commands.",
        )

    # Only commands operating on a project honor its SDK pin via --project.
    project = _project_hint(command_args) if command in _PROJECT_COMMANDS else None
    try:
        context = SdkResolver(
            checkout_hint=Path(__file__).resolve().parents[4]
        ).resolve(explicit=sdk_selector, project=project)
    except SdkResolutionError as exc:
        name = command
        if command in _RESOURCE_COMMANDS or command in {"project", "toolchain", "schema"}:
            name = subcommand_name(command, command_args)
        return emit_error(
            name, requested_output_format(command_args), "ECOS_SDK_RESOLUTION_FAILED",
            str(exc), ExitCode.CONFIG,
            suggestion=(
                None if command == "schema"
                else "Run 'ecos sdk current' to inspect SDK selection."
            ),
        )

    if command == "schema":
        return run_schema(command_args)
    if command == "toolchain":
        return run_toolchain(command_args, context)
    if command in _RESOURCE_COMMANDS:
        return run_resource(command_args, context, command)
    return _PROJECT_COMMANDS[command](command_args, context)
