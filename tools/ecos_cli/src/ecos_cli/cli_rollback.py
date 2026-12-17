"""Retain one verified, local rollback point for the managed host CLI."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Optional, Sequence

from . import host_cli
from .host_cli import InstallerError, ROLLBACK


def _digest(path: Path) -> Optional[str]:
    return host_cli._fingerprint(path, portable=True)


def _copy(source: Path, target: Path, expected: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)
    if _digest(target) != expected:
        raise InstallerError(f"CLI files changed while copying {source}")


def _snapshot(
    host: Path, *, check_current: bool,
) -> dict[Path, tuple[Optional[str], Optional[str]]]:
    from .installer import _cli_paths

    folder = host / ROLLBACK
    if not os.path.lexists(folder):
        raise InstallerError(f"no previous CLI upgrade to roll back at {host}")
    pairs = host_cli._read_record(folder, host, _cli_paths(), snapshot=True)
    for i, (relative, (before, after)) in enumerate(pairs.items()):
        if _digest(folder / str(i)) != before:
            raise InstallerError(f"previous CLI backup is missing or changed: {relative}")
        if check_current and _digest(host / relative) != after:
            raise InstallerError(f"CLI file changed since the upgrade: {relative}")
    return pairs


def stage_snapshot(host: Path, staged: Path, files: Sequence[Path]) -> None:
    """Publish the saved files under the same journal as the incoming CLI."""
    host_cli.validate_paths(host, (ROLLBACK,))
    if os.path.lexists(host / ROLLBACK):
        # Never replace an unknown directory, even when upgrading again.
        _snapshot(host, check_current=False)
    folder = staged / ROLLBACK
    folder.mkdir()
    entries = {}
    for i, relative in enumerate(files):
        before = _digest(host / relative)
        if before is not None:
            _copy(host / relative, folder / str(i), before)
        entries[relative.as_posix()] = [before, _digest(staged / relative)]
    host_cli._write_record(folder, host, entries, snapshot=True)


def _plan(host: Path) -> tuple[str, str, dict[Path, tuple[Optional[str], Optional[str]]]]:
    if host.resolve() != host:
        raise InstallerError(f"refusing redirected CLI prefix: {host}")
    if os.path.lexists(host / host_cli._PENDING):
        raise InstallerError(f"recover the interrupted CLI installation at {host} before rollback")
    pairs = _snapshot(host, check_current=True)
    saved = {
        relative: (host / ROLLBACK / str(i) if before is not None else None)
        for i, (relative, (before, _)) in enumerate(pairs.items())
    }
    current = host_cli.installed_identity(host)
    previous = host_cli.installed_identity(host, saved)
    if current is None or previous is None:
        raise InstallerError(f"incomplete CLI rollback point at {host}")
    old, new = host_cli.version_key(previous[0]), host_cli.version_key(current[0])
    if previous[1] != current[1] or old[0] != new[0] or old >= new:
        raise InstallerError(f"incompatible CLI rollback point at {host}")
    return current[0], previous[0], pairs


def available(host: Path) -> bool:
    """A status query must not write a lock file or modify a broken backup."""
    try:
        _plan(host)
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def rollback(host: Path, *, dry_run: bool) -> dict[str, Any]:
    """Consume the backup only after the restored launcher passes its health check."""
    current, version, pairs = _plan(host)
    if not dry_run:
        from . import cli_health

        with host_cli.installation_lock(host), tempfile.TemporaryDirectory(
            prefix=".ecos-cli-revert-", dir=host
        ) as directory:
            if _plan(host) != (current, version, pairs):
                raise InstallerError("CLI rollback plan changed before staging")
            staged = Path(directory)
            remove = [ROLLBACK]
            for i, (relative, (before, _)) in enumerate(pairs.items()):
                if before is None:
                    remove.append(relative)
                else:
                    _copy(host / ROLLBACK / str(i), staged / relative, before)
            if _plan(host) != (current, version, pairs):
                raise InstallerError("CLI rollback plan changed during staging")
            with host_cli.publish(host, staged, (*pairs, ROLLBACK), remove=remove):
                cli_health.verify(host, version)
    return {
        "current_version": current, "version": version, "root": str(host),
        "source": "local", "dry_run": dry_run, "changed": not dry_run,
        "state": "planned" if dry_run else "rolled-back",
    }
