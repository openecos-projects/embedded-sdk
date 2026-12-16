"""Resource and schema inspection and shell completion commands."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

from .cli_common import (
    EcosArgumentParser,
    ExitCode,
    UsageError,
    add_output_format,
    emit_diagnostic,
    emit_json,
    envelope,
    subcommand_name,
    usage_error,
)
from .cli_errors import project_error
from .diagnostics import diagnostic
from .progress import ConsoleProgress
from .sdk_context import SdkContext


def run_completion(argv: Sequence[str]) -> int:
    from . import completion

    parser = EcosArgumentParser(
        prog="ecos completion",
        description="Generate shell completion for ECOS.",
    )
    parser.add_argument("shell", choices=completion.SUPPORTED_SHELLS)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error(
            "completion", argv, exc,
            suggestion="Choose bash, zsh, fish, or powershell.",
        )
    print(completion.generate(args.shell), end="")
    return int(ExitCode.OK)


def run_resource(
    argv: Sequence[str], sdk_context: SdkContext, resource: str
) -> int:
    from . import project, project_model

    parser = EcosArgumentParser(
        prog=f"ecos {resource}",
        description=f"Inspect SDK {resource} manifests and capabilities.",
    )
    commands = parser.add_subparsers(dest="resource_command", required=True)
    listing = commands.add_parser("list", help=f"list SDK {resource}s")
    description = commands.add_parser("describe", help=f"describe one SDK {resource}")
    description.add_argument("id", metavar="ID")
    for command in (listing, description):
        add_output_format(command)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error(subcommand_name(resource, argv), argv, exc)

    command_name = f"{resource}.{args.resource_command}"
    operations = {
        "board": (project_model.list_boards, project_model.describe_board, "boards"),
        "target": (project_model.list_targets, project_model.describe_target, "targets"),
        "component": (
            project_model.list_components, project_model.describe_component, "components"
        ),
        "driver": (project_model.list_drivers, project_model.describe_driver, "drivers"),
        "device": (project_model.list_devices, project_model.describe_device, "devices"),
    }
    list_items, describe_item, collection_name = operations[resource]
    try:
        data = (
            list_items(sdk_context)
            if args.resource_command == "list"
            else describe_item(sdk_context, args.id)
        )
    except (project.ProjectError, project_model.ProjectModelError) as exc:
        return project_error(command_name, args.output_format, exc)

    if args.output_format == "json":
        emit_json(envelope(command_name, "ok", data))
    elif args.resource_command == "list":
        console = ConsoleProgress()
        for item in data[collection_name]:
            console.info(f"{item['id']}  {item['name']}")
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    return int(ExitCode.OK)


def run_schema(argv: Sequence[str]) -> int:
    from . import schema_contract

    parser = EcosArgumentParser(
        prog="ecos schema", description="Inspect and validate packaged manifest schemas."
    )
    commands = parser.add_subparsers(dest="schema_command", required=True)
    listing = commands.add_parser("list", help="list available manifest schemas")
    description = commands.add_parser("describe", help="show one JSON Schema")
    description.add_argument("kind", choices=tuple(schema_contract.SCHEMA_FILES))
    validation = commands.add_parser("validate", help="validate one YAML or JSON manifest")
    validation.add_argument("kind", choices=tuple(schema_contract.SCHEMA_FILES))
    validation.add_argument("path", type=Path, metavar="PATH")
    for command in (listing, description, validation):
        add_output_format(command)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error(subcommand_name("schema", argv), argv, exc)

    command_name = f"schema.{args.schema_command}"
    try:
        if args.schema_command == "list":
            data = schema_contract.list_schemas()
        elif args.schema_command == "describe":
            data = schema_contract.describe_schema(args.kind)
        else:
            data = schema_contract.validate_file(args.kind, args.path)
    except schema_contract.SchemaValidationError as exc:
        item = diagnostic(
            "ECOS_SCHEMA_INVALID", "error", str(exc), resource=exc.kind,
            field=exc.field, actual=exc.actual, expected=exc.expected,
            suggestion="Check the manifest against 'ecos schema describe KIND'.",
        )
        return emit_diagnostic(
            command_name, args.output_format, item, ExitCode.CONFIG, show_suggestion=False
        )

    if args.output_format == "json":
        emit_json(envelope(command_name, "ok", data))
    elif args.schema_command == "list":
        for item in data["schemas"]:
            print(f"{item['kind']} v{item['version']}  {item['manifest']}")
    else:
        print(json.dumps(data, indent=2, ensure_ascii=False))
    return int(ExitCode.OK)
