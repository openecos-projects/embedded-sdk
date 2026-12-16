"""Project validation, configuration, environment checks, build and clean commands."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from .cli_common import (
    EcosArgumentParser,
    ExitCode,
    UsageError,
    add_output_format,
    emit_json,
    envelope,
    usage_error,
)
from .cli_errors import build_error, project_error
from .progress import ConsoleProgress
from .sdk_context import SdkContext


def run_validate(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import configuration, project, project_model

    parser = EcosArgumentParser(
        prog="ecos validate",
        description="Validate and resolve an ECOS project without writing files.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("validate", argv, exc)
    try:
        data = configuration.validate_project(sdk_context, project_root=args.project)
        if args.output_format == "json":
            emit_json(envelope("validate", "ok", data))
        else:
            console = ConsoleProgress()
            console.info(f"Project is valid: {data['path']}")
            console.info(f"Board: {data['board'] or 'none'}")
            console.info(f"Target: {data['target']}")
            console.info(f"Fingerprint: {data['source_fingerprint']}")
        return int(ExitCode.OK)
    except (
        project.ProjectError,
        project_model.ProjectModelError,
        configuration.ConfigurationError,
    ) as exc:
        return project_error("validate", args.output_format, exc)


def run_configure(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import configuration, project, project_model

    parser = EcosArgumentParser(
        prog="ecos configure",
        description="Generate resolved CMake and Kconfig inputs for an ECOS project.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    parser.add_argument("--dry-run", action="store_true", help="resolve without writing files")
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("configure", argv, exc)
    try:
        result = configuration.configure_project(
            sdk_context, project_root=args.project, dry_run=args.dry_run
        )
        data = result.data
        if args.output_format == "json":
            emit_json(envelope("configure", "ok", data))
        else:
            console = ConsoleProgress()
            action = "would update" if args.dry_run and data["changed"] else (
                "updated" if data["changed"] else "already current"
            )
            console.info(f"Project configuration {action}: {data['path']}")
            console.info(f"Generated directory: {data['generated']['directory']}")
            console.info(f"Fingerprint: {data['configuration_fingerprint']}")
        return int(ExitCode.OK)
    except (
        project.ProjectError,
        project_model.ProjectModelError,
        configuration.ConfigurationError,
    ) as exc:
        return project_error("configure", args.output_format, exc)


def run_menuconfig(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import configuration, project, project_model

    parser = EcosArgumentParser(
        prog="ecos menuconfig",
        description="Interactively configure an ECOS project.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("menuconfig", argv, exc)
    try:
        result = configuration.menuconfig_project(
            sdk_context, project_root=args.project
        )
        data = result.data
        console = ConsoleProgress()
        project_config = Path(data["path"]) / configuration.PROJECT_CONFIG_FILE
        if project_config.is_file():
            console.info(f"User configuration: {project_config}")
        console.info(f"Generated directory: {data['generated']['directory']}")
        console.info(f"Fingerprint: {data['configuration_fingerprint']}")
        return int(ExitCode.OK)
    except (
        project.ProjectError,
        project_model.ProjectModelError,
        configuration.ConfigurationError,
    ) as exc:
        return project_error("menuconfig", "text", exc)


def run_clean(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import build, project

    parser = EcosArgumentParser(
        prog="ecos clean",
        description="Remove recognized CMake build outputs from an ECOS project.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    parser.add_argument("--dry-run", action="store_true", help="show what would be removed")
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("clean", argv, exc)
    try:
        data = build.clean_project(
            context=sdk_context, project_root=args.project, dry_run=args.dry_run
        )
    except project.ProjectError as exc:
        return project_error("clean", args.output_format, exc)
    except build.BuildError as exc:
        return build_error("clean", args.output_format, exc)
    if args.output_format == "json":
        emit_json(envelope("clean", "ok", data))
    else:
        console = ConsoleProgress()
        if not data["paths"]:
            console.info(f"No build outputs found: {data['path']}")
        elif args.dry_run:
            console.info(f"Would remove: {data['paths'][0]}")
        else:
            console.info(f"Build outputs removed: {data['paths'][0]}")
    return int(ExitCode.OK)


def run_doctor(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import doctor

    parser = EcosArgumentParser(
        prog="ecos doctor",
        description="Inspect project, build tools, toolchain, and Board connections.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("doctor", argv, exc)
    data = doctor.inspect_environment(sdk_context, project_root=args.project)
    if args.output_format == "json":
        emit_json(envelope(
            "doctor", "ok" if data["valid"] else "error",
            {key: value for key, value in data.items() if key != "diagnostics"},
            data["diagnostics"],
        ))
    else:
        console = ConsoleProgress()
        for name, check in data["checks"].items():
            if name == "host_tools":
                for tool_name, item in check.items():
                    console.info(f"{tool_name}: {item['state']}")
            else:
                console.info(f"{name}: {check['state']}")
        for item in data["diagnostics"]:
            if item["severity"] == "error":
                console.error(f"[{item['code']}] {item['message']}")
            else:
                console.warning(f"[{item['code']}] {item['message']}")
    return int(ExitCode.OK if data["valid"] else ExitCode.CONFIG)


def run_build(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import build, project, project_model

    parser = EcosArgumentParser(
        prog="ecos build",
        description="Build an ECOS project with its selected Target/SoC.",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=Path.cwd(),
        metavar="DIRECTORY",
        help="project directory (default: current directory)",
    )
    parser.add_argument("--clean", action="store_true", help="remove build outputs")
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("build", argv, exc)
    try:
        data = build.build_project(
            sdk_context, project_root=args.project, clean=args.clean,
            json_output=args.output_format == "json",
        )
        if args.output_format == "json":
            emit_json(envelope("build", "ok", data))
        else:
            console = ConsoleProgress()
            if data["clean"]:
                if data["removed"]:
                    console.info(f"Build outputs removed: {data['paths'][0]}")
                else:
                    console.info(f"No build outputs found: {data['path']}")
            else:
                console.info(f"Project built: {data['path']}")
                console.info(f"Target: {data['target']}")
                for output in data["outputs"].values():
                    console.info(f"Output: {output}")
        return int(ExitCode.OK)
    except (project.ProjectError, project_model.ProjectModelError) as exc:
        return project_error("build", args.output_format, exc)
    except build.BuildError as exc:
        return build_error("build", args.output_format, exc)
