"""Read CLI identities without importing a package or requiring third-party modules."""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional, Sequence

from .dependencies import PYTHON_DEPENDENCY_RELATIVE_ROOT


class InstallerError(RuntimeError):
    """An SDK installation cannot be completed safely."""


PACKAGE = Path("lib/ecos/cli/ecos_cli")
LAUNCH_DESCRIPTOR = Path("share/ecos/cli-launch.json")
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:(\.dev|a|b|rc|\.post)(\d+))?")
_PHASE = {".dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, ".post": 5}


def version_key(version: str) -> tuple[int, ...]:
    """Order the PEP 440 forms used by the SDK. Refuse unrecognized versions."""
    match = _VERSION.fullmatch(version)
    if not match:
        raise InstallerError(f"unsupported CLI version: {version!r}")
    major, minor, patch, phase, number = match.groups()
    return int(major), int(minor), int(patch), _PHASE[phase], int(number or 0)


def identity(package: Path) -> tuple[str, str]:
    path = package / "__init__.py"
    if not (package / "cli.py").is_file() or not path.is_file():
        raise InstallerError(f"incomplete ECOS CLI package: {package}")
    try:
        module = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, UnicodeError) as exc:
        raise InstallerError(f"invalid CLI metadata: {path}") from exc
    values: dict[str, str] = {}
    for stmt in module.body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        target = stmt.targets[0]
        if isinstance(target, ast.Name) and target.id in {"__version__", "__schema_version__"}:
            if (
                target.id in values
                or not isinstance(stmt.value, ast.Constant)
                or not isinstance(stmt.value.value, str)
            ):
                raise InstallerError(f"invalid CLI metadata: {path}")
            values[target.id] = stmt.value.value
    if not values.get("__version__") or not values.get("__schema_version__"):
        raise InstallerError(f"missing CLI version or schema: {path}")
    version_key(values["__version__"])
    return values["__version__"], values["__schema_version__"]


def validate_paths(host: Path, files: Sequence[Path]) -> None:
    for relative in files:
        path = host / relative
        if path.resolve() != path or path.is_symlink():
            raise InstallerError(f"refusing linked host CLI path: {path}")
        directory = relative in (PACKAGE, PYTHON_DEPENDENCY_RELATIVE_ROOT)
        if path.exists() and not (path.is_dir() if directory else path.is_file()):
            raise InstallerError(f"unexpected host CLI path: {path}")


def installed_identity(host: Path) -> Optional[tuple[str, str]]:
    validate_paths(host, (PACKAGE, LAUNCH_DESCRIPTOR, Path("bin/ecos")))
    package = host / PACKAGE
    if not package.exists():
        return None
    if not (host / LAUNCH_DESCRIPTOR).is_file() or not (host / "bin/ecos").is_file():
        raise InstallerError(f"missing ECOS host launcher or descriptor at {host}")
    try:
        launch = json.loads((host / LAUNCH_DESCRIPTOR).read_text(encoding="utf-8"))
    except ValueError as exc:
        raise InstallerError(f"invalid ECOS launcher descriptor at {host}") from exc
    if (
        not isinstance(launch, dict)
        or launch.get("schema_version") != 1
        or launch.get("script") != str(host / "bin/ecos")
    ):
        raise InstallerError(f"ECOS launcher descriptor does not identify {host / 'bin/ecos'}")
    return identity(package)


@contextmanager
def publish(host: Path, staged: Path, files: Sequence[Path]) -> Iterator[None]:
    """Replace only managed paths. Restore them if publication or final registration fails."""
    validate_paths(host, files)
    backup = Path(tempfile.mkdtemp(prefix=".ecos-cli-backup-", dir=host))
    published: list[Path] = []
    try:
        for relative in files:
            target = host / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                original = backup / relative
                original.parent.mkdir(parents=True, exist_ok=True)
                target.replace(original)
            published.append(relative)
            (staged / relative).replace(target)
        yield
    except BaseException:
        # Keep the backup if restoration itself fails.
        for relative in reversed(published):
            target = host / relative
            original = backup / relative
            if os.path.lexists(target):
                target.replace(staged / relative)
            if original.exists():
                original.replace(target)
        shutil.rmtree(backup, ignore_errors=True)
        raise
    shutil.rmtree(backup, ignore_errors=True)
