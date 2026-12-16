"""SDK registry, pinning and installation commands."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Optional, Sequence

from . import sdk_manifest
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
from .diagnostics import diagnostic
from .progress import ConsoleProgress
from .sdk_registry import SdkRegistry, SdkRegistryError
from .sdk_resolver import SdkResolutionError, SdkResolver, write_project_pin


def create_sdk_parser() -> argparse.ArgumentParser:
    parser = EcosArgumentParser(
        prog="ecos sdk",
        description="Register, select, and inspect ECOS SDK versions.",
    )
    parser.add_argument("--registry", type=Path, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="sdk_command", required=True)

    register = commands.add_parser("register", help="register an SDK checkout or installation")
    register.add_argument("path", type=Path)
    register.add_argument("--name")
    register.add_argument("--kind", choices=("checkout", "release"), default="checkout")
    register.add_argument("--activate", action="store_true")
    register.add_argument("--replace", action="store_true")

    commands.add_parser("list", help="list registered SDKs")

    current = commands.add_parser("current", help="resolve the SDK selected for a project")
    current.add_argument("--project", type=Path, default=Path.cwd())
    current.add_argument("--sdk", dest="explicit_sdk")

    use = commands.add_parser("use", help="set the globally active SDK")
    use.add_argument("selector")

    pin = commands.add_parser("pin", help="pin a registered SDK to a project")
    pin.add_argument("selector")
    pin.add_argument("--project", type=Path, default=Path.cwd())

    unregister = commands.add_parser("unregister", help="remove an SDK registration")
    unregister.add_argument("name")

    uninstall = commands.add_parser("uninstall", help="remove a verified release installation")
    uninstall.add_argument("name")
    uninstall.add_argument("--dry-run", action="store_true")

    commands.add_parser("doctor", help="validate all registered SDK paths")

    for command_parser in commands.choices.values():
        add_output_format(command_parser)
    return parser


def _print_sdk_data(command: str, data: dict[str, Any], console: ConsoleProgress) -> None:
    if command in {"register", "use", "unregister"}:
        action = {
            "register": "Registered",
            "use": "Active SDK",
            "unregister": "Unregistered",
        }[command]
        console.info(f"{action}: {data['name']}")
        if command != "unregister":
            console.info(f"SDK: {data['entry']['sdk_id']} {data['entry']['sdk_version']}")
            console.info(f"Root: {data['entry']['root']}")
        return
    if command == "list":
        console.info(f"Registry: {data['registry']}")
        if not data["entries"]:
            console.info("No SDKs registered.")
        for entry in data["entries"]:
            marker = "*" if entry["active"] else " "
            console.info(
                f"{marker} {entry['name']}: {entry['sdk_version']} "
                f"({entry['kind']}) {entry['root']}"
            )
        return
    if command == "current":
        console.info(f"SDK: {data['sdk_id']} {data['sdk_version']}")
        console.info(f"Root: {data['root']}")
        console.info(f"Selected by: {data['source']}")
        return
    if command == "pin":
        console.info(f"Project SDK pinned: {data['pin']['registration']}")
        console.info(f"Pin file: {data['path']}")
        return
    if command == "uninstall":
        action = "Would remove" if data["dry_run"] else "Removed"
        console.info(f"{action} SDK release: {data['root']}")
        console.info(f"Registration: {data['name']}")
        return
    if command == "doctor":
        console.info(f"Registry: {data['registry']}")
        for entry in data["entries"]:
            console.info(f"{entry['name']}: {entry['state']} ({entry['root']})")
            if entry["error"]:
                console.warning(entry["error"])
        console.info("Registry state: valid" if data["valid"] else "Registry state: invalid")


def run_sdk(argv: Sequence[str], *, global_sdk: Optional[str] = None) -> int:
    from . import installer

    parser = create_sdk_parser()
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error(
            subcommand_name("sdk", argv), argv, exc,
            suggestion="Run 'ecos sdk --help' for supported arguments.",
        )

    command = f"sdk.{args.sdk_command}"
    registry = SdkRegistry(args.registry)
    try:
        if args.sdk_command == "register":
            data = registry.register(
                args.path,
                name=args.name,
                kind=args.kind,
                activate=args.activate,
                replace=args.replace,
            )
        elif args.sdk_command == "list":
            state = registry.load()
            data = {
                "registry": str(registry.path),
                "active": state["active"],
                "entries": [
                    {"name": name, "active": state["active"] == name, **entry}
                    for name, entry in state["sdks"].items()
                ],
            }
        elif args.sdk_command == "current":
            context = SdkResolver(
                registry,
                checkout_hint=Path(__file__).resolve().parents[4],
            ).resolve(explicit=args.explicit_sdk or global_sdk, project=args.project)
            data = context.as_dict()
        elif args.sdk_command == "use":
            data = registry.use(args.selector)
        elif args.sdk_command == "pin":
            name, entry = registry.find(args.selector)
            context = sdk_manifest.context_from_root(
                Path(entry["root"]),
                kind=entry["kind"],
                source="pin-command",
                registration_name=name,
            )
            data = write_project_pin(args.project, context)
        elif args.sdk_command == "unregister":
            data = registry.unregister(args.name)
        elif args.sdk_command == "uninstall":
            data = installer.uninstall_sdk_release(
                registry, args.name, dry_run=args.dry_run
            )
        else:
            data = registry.doctor()

        diagnostics: list[dict[str, Any]] = []
        if args.sdk_command == "doctor" and not data["valid"]:
            diagnostics.append(
                diagnostic(
                    "ECOS_SDK_REGISTRY_INVALID",
                    "warning",
                    "one or more registered SDK paths are invalid",
                    suggestion="Repair the path or unregister the stale entry.",
                )
            )
        if args.output_format == "json":
            emit_json(envelope(command, "ok", data, diagnostics))
        else:
            console = ConsoleProgress()
            _print_sdk_data(args.sdk_command, data, console)
        return int(ExitCode.OK)
    except (
        SdkRegistryError,
        sdk_manifest.SdkManifestError,
        SdkResolutionError,
        installer.InstallerError,
    ) as exc:
        return emit_error(
            command,
            args.output_format,
            "ECOS_SDK_CONFIG_INVALID",
            str(exc),
            ExitCode.CONFIG,
        )
