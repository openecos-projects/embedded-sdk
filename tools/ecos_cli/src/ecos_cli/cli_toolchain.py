"""Toolchain detection, installation and status commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

from . import toolchain
from .cli_common import (
    EcosArgumentParser,
    ExitCode,
    UsageError,
    add_output_format,
    emit_json,
    envelope,
    subcommand_name,
    usage_error,
)
from .cli_errors import toolchain_error
from .diagnostics import diagnostic
from .progress import ConsoleProgress
from .sdk_context import SdkContext


def _add_selection_options(parser: argparse.ArgumentParser) -> None:
    add_output_format(parser)
    parser.add_argument("--manifest", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--host", help=argparse.SUPPRESS)


def create_toolchain_parser(sdk_context: SdkContext) -> argparse.ArgumentParser:
    parser = EcosArgumentParser(
        prog="ecos toolchain",
        description="Detect, inspect, and install the SDK-pinned RISC-V toolchain.",
    )
    commands = parser.add_subparsers(dest="toolchain_command", required=True)
    default_toolchain_prefix = toolchain.default_prefix()

    detect = commands.add_parser("detect", help="detect the host and select its pinned asset")
    _add_selection_options(detect)

    status = commands.add_parser("status", help="inspect the selected toolchain installation")
    _add_selection_options(status)
    status.add_argument("--prefix", type=Path, default=default_toolchain_prefix)
    status.add_argument(
        "--custom",
        type=Path,
        metavar="DIRECTORY",
        help="inspect an explicitly supplied toolchain directory",
    )

    install = commands.add_parser("install", help="download and install the pinned toolchain")
    _add_selection_options(install)
    install.add_argument("--prefix", type=Path, default=default_toolchain_prefix)
    install.add_argument("--cache-dir", type=Path, default=toolchain.default_cache_root())
    install.add_argument("--archive", type=Path, help="install from a local archive")
    install.add_argument("--force", action="store_true", help="replace an invalid installation")
    install.add_argument(
        "--dry-run", action="store_true", help="show the install plan without writing or downloading"
    )
    return parser


def _load_selection(
    args: argparse.Namespace, sdk_context: SdkContext
) -> tuple[dict[str, Any], str]:
    manifest_path = args.manifest
    if manifest_path is None:
        manifest_path = (
            sdk_context.root
            / "tools"
            / "ecos_cli"
            / "src"
            / "ecos_cli"
            / "resources"
            / "toolchains"
            / toolchain.MANIFEST_NAME
        )
    manifest = toolchain.load_manifest(manifest_path)
    expected = sdk_context.manifest["toolchain"]
    if manifest["id"] != expected["id"] or manifest["release"] != expected["release"]:
        raise toolchain.ManifestError(
            "selected toolchain manifest does not match SDK requirement: "
            f"expected {expected['id']} {expected['release']}, "
            f"got {manifest['id']} {manifest['release']}"
        )
    host = args.host or toolchain.detect_host()
    toolchain.select_asset(manifest, host)
    return manifest, host


def _print_detection(data: dict[str, Any], console: Optional[ConsoleProgress] = None) -> None:
    emit = console.info if console else print
    asset = data["asset"]
    emit(f"Host: {data['host']}")
    emit(f"Toolchain: {data['name']} {data['release']}")
    emit(f"Tool prefix: {data['tool_prefix']}")
    emit(f"Asset: {asset['file']}")
    emit(f"SHA-256: {asset['sha256']}")


def _print_status(data: dict[str, Any], console: Optional[ConsoleProgress] = None) -> None:
    emit = console.info if console else print
    emit(f"State: {data['state']}")
    emit(f"Provider: {data['provider']}")
    emit(f"Root: {data['root']}")
    compiler = data["compiler"]
    emit(f"Compiler: {compiler['path']}")
    if compiler.get("version"):
        emit(f"Version: {compiler['version']}")
    if compiler.get("target_triplet"):
        emit(f"Target: {compiler['target_triplet']}")


def run_toolchain(argv: Sequence[str], sdk_context: SdkContext) -> int:
    parser = create_toolchain_parser(sdk_context)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error(
            subcommand_name("toolchain", argv), argv, exc,
            suggestion="Run 'ecos toolchain --help' for supported arguments.",
        )
    command = f"toolchain.{args.toolchain_command}"
    try:
        manifest, host = _load_selection(args, sdk_context)
        selection = toolchain.selection_data(manifest, host)
        selection["sdk"] = sdk_context.as_dict()
        if args.toolchain_command == "detect":
            payload = envelope(command, "ok", selection)
            if args.output_format == "json":
                emit_json(payload)
            else:
                _print_detection(selection, ConsoleProgress())
            return int(ExitCode.OK)

        prefix = args.prefix.expanduser().resolve()
        if args.toolchain_command == "status":
            if args.custom is not None:
                status = toolchain.installation_status(manifest, prefix, host, args.custom)
            elif prefix == toolchain.default_prefix().resolve():
                legacy_roots = (toolchain.legacy_prefix(),)
                if sdk_context.kind == "release":
                    legacy_roots += (sdk_context.root,)
                status = toolchain.compatible_installation_status(
                    manifest, prefix, host, legacy_roots=legacy_roots
                )
            else:
                status = toolchain.installation_status(manifest, prefix, host)
            diagnostics: list[dict[str, Any]] = []
            if status["provider"] == "custom":
                diagnostics.append(
                    diagnostic(
                        "ECOS_TOOLCHAIN_CUSTOM_PROVIDER",
                        "warning",
                        "the custom toolchain is not the SDK-pinned default",
                        resource=manifest["id"],
                        actual=status["root"],
                        expected=f"{manifest['name']} {manifest['release']}",
                        suggestion="Use the pinned provider for reproducible SDK builds.",
                    )
                )
            if status["state"] != "installed":
                suggestion = (
                    "Select a custom directory containing bin/riscv-none-elf-gcc."
                    if status["provider"] == "custom"
                    else "Run 'ecos toolchain install'."
                )
                diagnostics.append(
                    diagnostic(
                        "ECOS_TOOLCHAIN_NOT_READY",
                        "warning",
                        f"toolchain state is {status['state']}",
                        resource=manifest["id"],
                        actual=status["state"],
                        expected="installed",
                        suggestion=suggestion,
                    )
                )
            data = {"selection": selection, "installation": status}
            if status["state"] == "installed":
                debugger_name = manifest["tool_prefix"] + "gdb"
                if sys.platform == "win32":
                    debugger_name += ".exe"
                debugger = Path(status["active_root"]) / "bin" / debugger_name
                if debugger.is_file():
                    status["debugger"] = str(debugger.resolve())
            if args.output_format == "json":
                emit_json(envelope(command, "ok", data, diagnostics))
            else:
                console = ConsoleProgress()
                _print_detection(selection, console)
                _print_status(status, console)
                for item in diagnostics:
                    console.warning(item["message"])
            return int(ExitCode.OK)

        if args.dry_run:
            asset = selection["asset"]
            archive = (
                args.archive.expanduser().resolve()
                if args.archive
                else args.cache_dir.expanduser().resolve()
                / manifest["id"]
                / manifest["release"]
                / asset["file"]
            )
            plan = {
                "selection": selection,
                "prefix": str(prefix),
                "install_root": str(toolchain.shared_install_root(manifest, prefix, host)),
                "active_root": str(toolchain.shared_install_root(manifest, prefix, host)),
                "archive": str(archive),
                "download_required": args.archive is None and not archive.is_file(),
                "force": args.force,
                "changed": False,
                "dry_run": True,
            }
            if args.output_format == "json":
                emit_json(envelope(command, "ok", plan))
            else:
                console = ConsoleProgress()
                console.info("Dry run; no files were written and no network request was made.")
                _print_detection(selection, console)
                console.info(f"Install root: {plan['install_root']}")
                console.info(f"Active root: {plan['active_root']}")
                console.info(f"Archive: {plan['archive']}")
            return int(ExitCode.OK)

        console = ConsoleProgress(enabled=args.output_format == "text")
        result = toolchain.install_toolchain(
            manifest,
            prefix,
            host,
            args.cache_dir,
            archive_override=args.archive,
            force=args.force,
            progress=console.message,
            download_progress=console.download,
        )
        data = {"selection": selection, "installation": result}
        if args.output_format == "json":
            emit_json(envelope(command, "ok", data))
        else:
            _print_detection(selection, console)
            _print_status(result, console)
            console.info(
                "Installation completed." if result["changed"] else "Already installed."
            )
        return int(ExitCode.OK)
    except toolchain.ToolchainError as exc:
        return toolchain_error(command, args.output_format, exc)
