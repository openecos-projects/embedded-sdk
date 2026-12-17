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
from .progress import ConsoleProgress, format_bytes
from .sdk_registry import SdkRegistry, SdkRegistryError
from .sdk_resolver import SdkResolutionError, SdkResolver, write_project_pin


def create_sdk_parser() -> argparse.ArgumentParser:
    parser = EcosArgumentParser(
        prog="ecos sdk",
        description="Register, select, and inspect ECOS SDK versions.",
    )
    parser.add_argument("--registry", type=Path, help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="sdk_command", required=True)

    available = commands.add_parser("available", help="list official 3.x SDK releases")
    install = commands.add_parser("install", help="install a release from GitHub or a local ZIP")
    install.add_argument("version", metavar="VERSION")
    install.add_argument("--archive", type=Path, metavar="ZIP", help="use a local release ZIP")
    install.add_argument("--sha256", help="expected SHA-256 of the local archive")
    update = commands.add_parser("update", help="update the global SDK to a newer release")
    update.add_argument("--check", action="store_true", help="check without installing")
    update.add_argument(
        "--with-cli", action="store_true", help="also upgrade the managed CLI from this release"
    )
    update.add_argument(
        "--project", type=Path, help="show effective project selection during --check or --dry-run"
    )
    for command in (available, install, update):
        command.add_argument("--prerelease", action="store_true", help="include prereleases")
    for command in (install, update):
        command.add_argument("--prefix", type=Path, help="parent of versioned SDK directories")
        command.add_argument("--no-activate", action="store_true", help="preserve the active SDK")
        command.add_argument("--dry-run", action="store_true", help="preview without installing")

    register = commands.add_parser("register", help="register an SDK checkout or installation")
    register.add_argument("path", type=Path)
    register.add_argument("--name")
    register.add_argument("--kind", choices=("checkout", "release"), default="checkout")
    register.add_argument("--activate", action="store_true")
    register.add_argument("--replace", action="store_true")

    listing = commands.add_parser("list", help="list registered SDKs")
    listing.add_argument(
        "--details", action="store_true", help="include release sizes and known project references"
    )
    listing.add_argument(
        "--project", action="append", type=Path, default=[], metavar="PATH",
        help="include an additional project when checking references with --details (repeatable)",
    )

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
    uninstall.add_argument(
        "--project", action="append", type=Path, default=[], metavar="PATH",
        help="also check this existing project for SDK references (repeatable)",
    )
    uninstall.add_argument(
        "--allow-pinned", action="store_true",
        help="acknowledge that pinned or unreadable projects may stop working",
    )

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
        console.info(f"Active SDK: {data['active'] or 'none'}")
        if not data["entries"]:
            console.info("No SDKs registered.")
        for entry in data["entries"]:
            marker = "*" if entry["active"] else " "
            console.info(
                f"{marker} {entry['name']}: {entry['sdk_version']} "
                f"({entry['kind']}, {entry['channel']}, {entry['state']}) {entry['root']}"
            )
            if entry["error"]:
                console.warning(entry["error"])
            if "size_bytes" in entry:
                size = entry["size_bytes"]
                usage = format_bytes(size) if size is not None else "not measured"
                removal = "blocked" if entry["blocked"] else "eligible"
                console.info(f"  Size: {usage} | Uninstall: {removal}")
                for message in entry["blockers"]:
                    if message != entry["error"]:
                        console.warning(message)
        if data.get("entries") and "size_bytes" in data["entries"][0]:
            console.info("Only known projects checked. Include moved or older projects with --project.")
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
        if data["blocked"]:
            action = "Cannot remove"
        console.info(f"{action} SDK release: {data['root']}")
        console.info(f"Registration: {data['name']}")
        for message in data["blockers"]:
            console.warning(message)
        if not data["blocked"]:
            for path in data["pinned_projects"]:
                console.warning(f"Project references this SDK: {path}")
            for path in data["rollback_projects"]:
                console.warning(f"Project rollback requires this SDK: {path}")
            for path in data["unverified_projects"]:
                console.warning(f"Cannot verify project: {path}")
        return
    if command == "doctor":
        console.info(f"Registry: {data['registry']}")
        for entry in data["entries"]:
            console.info(f"{entry['name']}: {entry['state']} ({entry['root']})")
            if entry["error"]:
                console.warning(entry["error"])
                console.info(entry["suggestion"])
        console.info("Registry state: valid" if data["valid"] else "Registry state: invalid")


def run_sdk(argv: Sequence[str], *, global_sdk: Optional[str] = None) -> int:
    from . import installer

    parser = create_sdk_parser()
    try:
        args = parser.parse_args(list(argv))
        if args.sdk_command == "list" and args.project and not args.details:
            raise UsageError("sdk list --project requires --details")
        if args.sdk_command == "update" and args.project and not (args.check or args.dry_run):
            raise UsageError("--project only shows selection during --check or --dry-run")
    except UsageError as exc:
        return usage_error(
            subcommand_name("sdk", argv), argv, exc,
            suggestion="Run 'ecos sdk --help' for supported arguments.",
        )

    command = f"sdk.{args.sdk_command}"
    registry = SdkRegistry(args.registry)
    if args.sdk_command in {"available", "install", "update"}:
        return _run_release_command(command, args, registry)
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
            if args.details:
                from .sdk_inventory import inspect_versions

                data = inspect_versions(registry, projects=args.project)
            else:
                data = registry.doctor()
        elif args.sdk_command == "current":
            context = SdkResolver(
                registry,
                checkout_hint=Path(__file__).resolve().parents[4],
            ).resolve(explicit=args.explicit_sdk or global_sdk, project=args.project)
            data = context.as_dict()
        elif args.sdk_command == "use":
            data = registry.use(args.selector)
        elif args.sdk_command == "pin":
            context = SdkResolver(registry).resolve_registered(args.selector, source="pin-command")
            data = write_project_pin(args.project, context)
        elif args.sdk_command == "unregister":
            data = registry.unregister(args.name)
        elif args.sdk_command == "uninstall":
            data = installer.uninstall_sdk_release(
                registry, args.name, dry_run=args.dry_run, projects=args.project,
                allow_pinned=args.allow_pinned,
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
                    suggestion="Review the suggested repair in each invalid entry.",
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


def run_self(argv: Sequence[str]) -> int:
    parser = EcosArgumentParser(prog="ecos self", description="Manage the shared host CLI.")
    commands = parser.add_subparsers(dest="self_command", required=True)
    update = commands.add_parser("update", help="update the managed CLI independently of SDKs")
    update.add_argument("--check", action="store_true")
    update.add_argument(
        "--rollback", action="store_true", help="restore the previous managed CLI without a download"
    )
    update.add_argument("--dry-run", action="store_true")
    update.add_argument("--prerelease", action="store_true")
    add_output_format(update)
    try:
        args = parser.parse_args(list(argv))
        if args.rollback and (args.prerelease or args.check):
            raise UsageError("--rollback accepts --dry-run but not --check or --prerelease")
    except UsageError as exc:
        return usage_error(subcommand_name("self", argv), argv, exc)
    return _run_release_command("self.update", args)


def _run_release_command(
    command: str, args: argparse.Namespace, registry: Optional[SdkRegistry] = None,
) -> int:
    from . import installer, release_source, sdk_updates

    fmt = args.output_format
    console = ConsoleProgress(enabled=fmt == "text")
    progress = console.transfer if fmt == "text" else None
    try:
        if command == "self.update":
            data = sdk_updates.update_cli(
                check=args.check, dry_run=args.dry_run, prerelease=args.prerelease,
                rollback=args.rollback, progress=progress,
            )
        elif command == "sdk.available":
            data = sdk_updates.available(prerelease=args.prerelease)
        else:
            assert registry is not None
            if command == "sdk.install" and (args.archive is None) != (args.sha256 is None):
                return emit_error(
                    command, fmt, "ECOS_USAGE_INVALID_ARGUMENTS",
                    "--archive and --sha256 must be supplied together", ExitCode.USAGE,
                )
            data = sdk_updates.install(
                registry, version=getattr(args, "version", None),
                prefix=args.prefix, activate=not args.no_activate,
                prerelease=args.prerelease, dry_run=args.dry_run,
                check=getattr(args, "check", False),
                archive=getattr(args, "archive", None), sha256=getattr(args, "sha256", None),
                with_cli=getattr(args, "with_cli", False), project=getattr(args, "project", None),
                progress=progress,
            )
    except release_source.ReleaseNetworkError as exc:
        return emit_error(command, fmt, "ECOS_RELEASE_NETWORK_FAILED", str(exc), ExitCode.NETWORK)
    except release_source.ReleaseSourceError as exc:
        return emit_error(command, fmt, "ECOS_RELEASE_INVALID", str(exc), ExitCode.CONFIG)
    except (
        installer.InstallerError, SdkRegistryError, SdkResolutionError,
        sdk_manifest.SdkManifestError, OSError, UnicodeError,
    ) as exc:
        return emit_error(command, fmt, "ECOS_INSTALL_FAILED", str(exc), ExitCode.CONFIG)
    if fmt == "json":
        emit_json(envelope(command, "ok", data))
    else:
        if command == "sdk.available":
            for item in data["releases"]:
                channel = "prerelease" if item["prerelease"] else "stable"
                size = item.get("archive_size")
                suffix = f"  {format_bytes(size)}" if size else ""
                console.info(f"{item['version']}  {channel}{suffix}")
            if not data["releases"]:
                console.info("No compatible SDK releases found.")
        else:
            if data.get("current_version"):
                console.info(f"Installed version: {data['current_version']}")
            if data.get("recovery_pending"):
                console.warning(data["suggestion"])
                return int(ExitCode.OK)
            console.info(f"Release: {data['version']}  {data['state']}")
            if "cli" in data:
                cli = data["cli"]
                target = f" -> {cli['version']}" if cli["action"] == "upgrade" else ""
                console.info(f"CLI: {cli['current_version']}{target} ({cli['action']})")
                if cli.get("compatibility") == "identity-checked":
                    console.info("CLI major version and schema match. Runtime checks run during upgrade.")
                if cli.get("rollback_available"):
                    console.info("Previous CLI available: ecos self update --rollback --dry-run")
            project = data.get("project")
            if project:
                if project["state"] == "unavailable":
                    console.warning(f"Project selection unavailable: {project['reason']}")
                else:
                    console.info(
                        f"Project SDK: {project['version']} -> {project['version_after']} "
                        f"({project['source']})"
                    )
            if data.get("rollback_available"):
                console.info("Previous CLI available: ecos self update --rollback --dry-run")
            if data.get("archive_size"):
                console.info(f"Release ZIP: {format_bytes(data['archive_size'])}")
            if data.get("root"):
                console.info(f"Root: {data['root']}")
            if "active" in data:
                if (data.get("check") or data.get("dry_run")) and data["active_after"] != data["active"]:
                    console.info(f"Active SDK would change from {data['active'] or 'none'} to {data['active_after']}")
                else:
                    console.info(f"Active SDK: {data['active'] or 'none'}")
                if getattr(args, "with_cli", False):
                    console.info("Project pins are unchanged.")
                else:
                    console.info("Project pins and the shared CLI are unchanged.")
            else:
                console.info("SDK registrations and project pins are unchanged.")
    return int(ExitCode.OK)
