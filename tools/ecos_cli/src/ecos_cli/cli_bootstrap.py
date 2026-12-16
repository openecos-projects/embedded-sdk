"""Upgrade a managed CLI from a local bundle, independently of SDK registration."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import dependencies, host_cli, installer, sdk_manifest
from .progress import ConsoleProgress


_CLI_OPTIONS = {"cli_only", "host_prefix", "allow_cli_downgrade", "dry_run", "output_format"}


def _validate_request(args: argparse.Namespace, source: Path, host: Path) -> None:
    for name, value in vars(args).items():
        if name not in _CLI_OPTIONS and value is not None and value is not False:
            option = "--" + name.replace("_", "-")
            raise host_cli.InstallerError(f"{option} cannot be used with --cli-only")
    if host == Path(host.anchor):
        raise host_cli.InstallerError("refusing to install the CLI at the filesystem root")
    for parent in (host, *host.parents):
        if (
            parent == source
            or (parent / sdk_manifest.MANIFEST_RELATIVE_PATH).is_file()
            or (parent / ".ecos/project.yml").is_file()
        ):
            raise host_cli.InstallerError(
                f"host CLI prefix must not be inside an SDK or project: {host}"
            )
    sdk_manifest.validate_sdk_root(source)
    host_cli.validate_paths(host, (dependencies.PYTHON_DEPENDENCY_RELATIVE_ROOT,))


def run(args: argparse.Namespace, source: Path, host: Path) -> int:
    """Use the installer's normal staging, dependency checks and rollback."""
    _validate_request(args, source, host)
    console = ConsoleProgress(enabled=args.output_format == "text")
    plan = installer.plan_host_cli(source, host, allow_cli_downgrade=args.allow_cli_downgrade)
    python_result = None
    if not args.dry_run:
        with installer._publish_cli(
            source, host, plan, allow_cli_downgrade=args.allow_cli_downgrade,
            install_python=True, progress=console.message,
        ) as result:
            python_result = result
    if args.output_format == "json":
        data = {
            "mode": "cli-only",
            "dry_run": args.dry_run,
            "sdk_root": str(source),
            "host_prefix": str(host),
            "host_cli": plan,
            "python_dependencies": {
                "root": str(host / dependencies.PYTHON_DEPENDENCY_RELATIVE_ROOT),
                "packages": list(dependencies.PYTHON_DEPENDENCIES),
                "installation": python_result,
            },
        }
        print(json.dumps(installer.result_envelope("ok", data), indent=2, ensure_ascii=False))
    else:
        if args.dry_run:
            console.info("Dry run. No files were written and no network request was made.")
        installer._print_cli_plan(plan, console)
        console.info(f"Launcher: {plan['launcher']}")
        if python_result is not None:
            console.info(f"Python dependencies: {python_result['state']}")
        console.info("SDK selection, shell profile and build tools are unchanged.")
    return 0
