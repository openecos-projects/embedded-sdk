"""Upgrade a managed CLI from a local bundle, independently of SDK registration."""

from __future__ import annotations

import argparse
from pathlib import Path

from . import dependencies, host_cli, sdk_manifest


_CLI_OPTIONS = {"cli_only", "host_prefix", "allow_cli_downgrade", "dry_run", "output_format"}


def validate_request(args: argparse.Namespace, source: Path, host: Path) -> None:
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
