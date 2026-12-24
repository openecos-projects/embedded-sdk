"""Project creation, discovery and selection commands."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Optional, Sequence

from .cli_common import (
    EcosArgumentParser,
    ExitCode,
    UsageError,
    add_output_format,
    emit_error,
    emit_json,
    envelope,
    subcommand_name,
    usage_error,
)
from .cli_errors import project_error
from .progress import ConsoleProgress
from .sdk_context import SdkContext


def create_project_parser() -> argparse.ArgumentParser:
    parser = EcosArgumentParser(
        prog="ecos project",
        description="Create and manage ECOS projects.",
    )
    commands = parser.add_subparsers(dest="project_command", required=True)
    listing = commands.add_parser(
        "list", help="list SDK examples and compatible Boards"
    )
    listing.add_argument(
        "--example", metavar="NAME", help="resolve compatibility for one SDK Example"
    )
    add_output_format(listing, help_text="output format")
    explain = commands.add_parser("explain", help="explain Example and Board compatibility")
    explain.add_argument("example", metavar="EXAMPLE")
    explain.add_argument("--board", required=True, metavar="ID")
    add_output_format(explain)
    info = commands.add_parser("info", help="inspect the selected project")
    info.add_argument("--project", type=Path, default=Path.cwd())
    add_output_format(info)

    migrate = commands.add_parser(
        "migrate", help="validate and migrate the project SDK or undo its last migration"
    )
    migrate.add_argument("selector", metavar="SELECTOR", nargs="?", help="registered SDK name or version")
    migrate.add_argument("--rollback", action="store_true", help="restore the previous project SDK files")
    migrate.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    migrate.add_argument("--dry-run", action="store_true", help="validate without changing the project")
    add_output_format(migrate)

    create = commands.add_parser("create", help="create a project from an SDK example")
    create.add_argument("example", metavar="EXAMPLE", help="SDK Example name")
    create.add_argument(
        "--name", help="project directory and CMake project name"
    )
    create.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        metavar="DIRECTORY",
        help="project parent directory (default: current directory)",
    )
    initial_hardware = create.add_mutually_exclusive_group()
    initial_hardware.add_argument("--board", help="initial Board ID")
    initial_hardware.add_argument("--target", help="initial Target/SoC ID")
    create.add_argument("--profile", help="initial configuration profile")
    create.add_argument(
        "--dry-run", action="store_true", help="show the plan without writing files"
    )
    create.add_argument(
        "--force", action="store_true", help="replace an existing project path"
    )
    add_output_format(create, help_text="output format")

    for command_name, argument_name, help_text in (
        ("set-board", "board", "select a Board and its mapped Target"),
        ("set-target", "target", "select a Target/SoC and clear the Board"),
        ("set-profile", "profile", "select a project configuration profile"),
    ):
        selection = commands.add_parser(command_name, help=help_text)
        selection.add_argument(argument_name, metavar=argument_name.upper())
        selection.add_argument(
            "--dry-run", action="store_true", help="validate without writing project metadata"
        )
        selection.add_argument(
            "--project",
            type=Path,
            default=Path.cwd(),
            metavar="DIRECTORY",
            help="project directory (default: current directory)",
        )
        add_output_format(selection, help_text="output format")
    return parser


def _print_project_data(data: dict[str, Any], console: ConsoleProgress) -> None:
    if data["dry_run"]:
        console.info("Dry run; no files were written.")
    else:
        console.info(f"Project created: {data['path']}")
    console.info(f"Example: {data['example']}")
    console.info(f"Project name: {data['name']}")
    if data["board"]:
        console.info(f"Board: {data['board']}")
    if data["target"]:
        console.info(f"Target: {data['target']}")
    if data["profile"]:
        console.info(f"Profile: {data['profile']}")
    console.info(f"Metadata: {data['metadata']}")
    if data["replaced"]:
        message = (
            "Existing project path will be replaced."
            if data["dry_run"]
            else "Existing project path was replaced."
        )
        console.warning(message)


def _print_project_list(data: dict[str, Any], console: ConsoleProgress) -> None:
    examples = data["examples"]
    sdk = data["sdk"]
    console.info(f"SDK Examples: {sdk['id']} {sdk['version']}")
    if not examples:
        console.info("No project examples are available.")
        return

    example_width = max(len("EXAMPLE"), *(len(item["name"]) for item in examples))
    board_values = [
        ", ".join(item["supported_boards"]) or "none" for item in examples
    ]
    board_width = max(len("BOARDS"), *(len(value) for value in board_values))
    console.info(
        f"{'EXAMPLE':<{example_width}}  "
        f"{'BOARDS':<{board_width}}  REQUIRES"
    )
    for item, boards in zip(examples, board_values):
        requirements = ", ".join(item["requires"]) or "none"
        console.info(
            f"{item['name']:<{example_width}}  "
            f"{boards:<{board_width}}  {requirements}"
        )


def _print_project_selection(data: dict[str, Any], console: ConsoleProgress) -> None:
    console.info(f"Project {'would update' if data['dry_run'] else 'updated'}: {data['path']}")
    console.info(f"Board: {data['board'] or 'none'}")
    console.info(f"Target: {data['target']}")


def _print_migration_preview(console: ConsoleProgress, preview: dict[str, Any]) -> None:
    console.info(f"Component compatibility: {preview['component_check']}")
    if preview["components"]:
        console.info("Components: " + ", ".join(preview["components"]))
    if preview["required_capabilities"]:
        console.info("Required capabilities: " + ", ".join(preview["required_capabilities"]))
    toolchain = preview["toolchain"]
    if toolchain:
        console.info(
            f"Required toolchain: {toolchain['id']} {toolchain['release']} "
            f"({toolchain['isa']}/{toolchain['abi']})"
        )
    else:
        console.info("Required toolchain: unknown")
    config = preview["configuration"]
    console.info(f"Configuration inputs: {config['state']}")
    if config["state"] == "changed":
        if config["previous_profile"] != config["profile"]:
            console.info(f"Profile: {config['previous_profile'] or 'none'} -> {config['profile'] or 'none'}")
        if config["changed_profile_symbols"]:
            console.info("Changed profile symbols: " + ", ".join(config["changed_profile_symbols"]))
        if config["kconfig_sources_changed"]:
            console.info("Kconfig sources changed. Reconfigure and check the resulting settings.")
    console.info(f"Build cleanup: {preview['build_cleanup']}")
    if preview["build_cleanup"] == "unverified":
        console.info("Inspect existing build files before rebuilding. Migration keeps them intact.")
    recovery = preview["rollback_sdk"]
    console.info(f"Rollback SDK: {recovery['state']}")
    if "reason" in recovery:
        console.info(recovery["reason"])
        console.info("Restoring project files does not install or register an SDK.")


def run_migrate(argv: Sequence[str], *, global_sdk: Optional[str] = None) -> int:
    """Resolve the destination independently of the project's old SDK pin."""
    from . import project, project_model
    from .project_migration import MigrationError, migrate_project
    from .sdk_resolver import SdkResolutionError

    command = "project.migrate"
    try:
        args = create_project_parser().parse_args(["migrate", *argv])
        if args.selector is not None and global_sdk is not None:
            raise UsageError("specify the SDK either as SELECTOR or with --sdk")
        selector = args.selector if args.selector is not None else global_sdk
        if args.rollback == bool(selector):
            raise UsageError("specify one registered SDK selector or --rollback")
    except UsageError as exc:
        return usage_error(command, argv, exc)
    try:
        data = migrate_project(
            selector, project_root=args.project, rollback=args.rollback, dry_run=args.dry_run
        )
    except SdkResolutionError as exc:
        return emit_error(
            command, args.output_format, "ECOS_SDK_RESOLUTION_FAILED", str(exc), ExitCode.CONFIG
        )
    except (MigrationError, OSError, ValueError) as exc:
        return emit_error(
            command, args.output_format, "ECOS_PROJECT_MIGRATION_FAILED", str(exc), ExitCode.CONFIG
        )
    except (project.ProjectError, project_model.ProjectModelError) as exc:
        return project_error(command, args.output_format, exc)

    if args.output_format == "json":
        emit_json(envelope(command, "ok", data))
    else:
        console = ConsoleProgress()
        console.info(f"Project: {data['path']}")
        for key, label in (("previous", "Previous SDK"), ("sdk", "Selected SDK")):
            sdk = data[key]
            console.info(f"{label}: {sdk['id']} {sdk['version']} ({sdk['registration'] or 'unpinned'})")
        if args.dry_run:
            _print_migration_preview(console, data["preview"])
            console.info("Dry run. No files were written.")
        elif not data["changed"]:
            console.info("Project SDK is already selected.")
        elif args.rollback:
            console.info("Previous project SDK files restored.")
        else:
            console.info(f"Migration backup: {data['backup']}")
    return int(ExitCode.OK)


def run_project(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import project, project_model

    if argv and argv[0] == "migrate":
        return run_migrate(argv[1:])
    parser = create_project_parser()
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error(
            subcommand_name("project", argv), argv, exc,
            suggestion="Run 'ecos project --help' for supported arguments.",
        )

    command = f"project.{args.project_command}"
    try:
        if args.project_command == "list":
            data = project_model.list_examples(sdk_context, example_name=args.example)
        elif args.project_command == "explain":
            data = project.explain_compatibility(sdk_context, args.example, args.board)
        elif args.project_command == "info":
            data = project.project_info(sdk_context, args.project)
        elif args.project_command == "create":
            data = project.create_project(
                sdk_context,
                args.example,
                name=args.name,
                parent=args.path,
                board=args.board,
                target=args.target,
                profile=args.profile,
                dry_run=args.dry_run,
                force=args.force,
            )
        elif args.project_command == "set-board":
            data = project.set_board(
                sdk_context,
                args.board,
                project_root=args.project,
                dry_run=args.dry_run,
            )
        elif args.project_command == "set-target":
            data = project.set_target(
                sdk_context,
                args.target,
                project_root=args.project,
                dry_run=args.dry_run,
            )
        elif args.project_command == "set-profile":
            data = project.set_profile(
                sdk_context,
                args.profile,
                project_root=args.project,
                dry_run=args.dry_run,
            )
        if args.output_format == "json":
            emit_json(envelope(command, "ok", data))
        elif args.project_command == "list":
            _print_project_list(data, ConsoleProgress())
        elif args.project_command == "explain":
            console = ConsoleProgress()
            status = "compatible" if data["compatible"] else "incompatible"
            console.info(f"{data['example']} / {data['board']} ({data['target']}): {status}")
            for reason in data["reasons"]:
                if reason["kind"] == "explicit_exclusion":
                    console.info(f"  - explicitly excluded by {reason['check']}")
                else:
                    console.info(f"  - missing {reason['name']}: check {reason['check']}")
        elif args.project_command == "create":
            _print_project_data(data, ConsoleProgress())
        elif args.project_command == "info":
            console = ConsoleProgress()
            for key in ("path", "name", "example", "board", "target", "profile"):
                console.info(f"{key}: {data[key]}")
            console.info(f"SDK: {data['sdk']['id']} {data['sdk']['version']}")
            console.info(f"Configured: {data['configured']}; built: {data['built']}")
        elif args.project_command == "set-profile":
            console = ConsoleProgress()
            console.info(f"Project updated: {data['path']}")
            console.info(f"Profile: {data['profile']}")
        else:
            _print_project_selection(data, ConsoleProgress())
        return int(ExitCode.OK)
    except (project.ProjectError, project_model.ProjectModelError) as exc:
        return project_error(command, args.output_format, exc)
