"""Validate the managed CLI without importing candidate code into the updater."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from . import dependencies, host_cli
from .host_cli import InstallerError


def _literal(path: Path, name: str) -> object:
    try:
        module = ast.parse(path.read_text(encoding="utf-8"))
        values = [
            node.value for node in module.body
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name
        ]
        value, = values
        return ast.literal_eval(value)
    except (OSError, SyntaxError, ValueError, TypeError, RecursionError) as exc:
        raise InstallerError(f"cannot verify {name} in {path}") from exc


def check_update_contract(package: Path, host: Path, launcher: str) -> None:
    """Self updates reuse this installer's launcher and private environment."""
    for filename, field, current in (
        ("installer.py", "INSTALLED_ECOS_LAUNCHER", launcher),
        ("dependencies.py", "PYTHON_DEPENDENCIES", dependencies.PYTHON_DEPENDENCIES),
    ):
        path = package / filename
        if path.is_file() or (host / host_cli.PACKAGE / filename).exists():
            if _literal(path, field) != current:
                raise InstallerError(f"the incoming CLI requires a different {field}")


def python_dependency_identity(packages: Sequence[str]) -> dict[str, object]:
    return {
        "schema_version": 1,
        "python_executable": str(Path(sys.executable).resolve()),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}",
        "packages": list(packages),
    }


# -S prevents a globally installed package from masking a missing private one.
# -B keeps the recovery journal valid even when the interpreter ignores its env.
_PROBE = """
import sys
from importlib.metadata import version
sys.path.insert(0, sys.argv[1])
import kconfiglib, menuconfig, serial, yaml, jsonschema
if sys.platform == "win32":
    import curses
loaded = {"PyYAML": yaml.__version__, "pyserial": serial.__version__}
for requirement in sys.argv[2:]:
    name, pin = requirement.split("==", 1)
    expected, _, marker = pin.partition(";")
    if marker.strip() == "sys_platform == 'win32'" and sys.platform != "win32":
        continue
    if version(name) != expected.strip() or loaded.get(name, expected.strip()) != expected.strip():
        raise SystemExit(1)
"""


def valid_dependencies(root: Path, packages: Sequence[str]) -> bool:
    try:
        marker = (root / dependencies.PYTHON_DEPENDENCY_MARKER).read_text(encoding="utf-8")
        if json.loads(marker) != python_dependency_identity(packages):
            return False
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-c", _PROBE, str(root), *packages],
            capture_output=True, timeout=30,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def verify(host: Path, version: str, *, check_python: bool = True) -> None:
    """Exercise the newly published launcher while the old CLI is recoverable."""
    identity = host_cli.installed_identity(host)
    if identity is None or identity[0] != version:
        raise InstallerError(f"installed CLI does not match expected version {version}")
    descriptor = json.loads((host / host_cli.LAUNCH_DESCRIPTOR).read_text(encoding="utf-8"))
    interpreter = str(Path(sys.executable).resolve())
    if descriptor.get("python_executable") != interpreter:
        raise InstallerError("CLI launcher uses a different Python interpreter")
    requirements = host / host_cli.PACKAGE / "dependencies.py"
    if check_python and requirements.is_file():
        pins = _literal(requirements, "PYTHON_DEPENDENCIES")
        if (
            not isinstance(pins, (list, tuple)) or not all(isinstance(p, str) for p in pins)
            or not valid_dependencies(host / dependencies.PYTHON_DEPENDENCY_RELATIVE_ROOT, pins)
        ):
            raise InstallerError("managed CLI private Python dependencies failed validation")
    try:
        result = subprocess.run(
            [interpreter, "-I", "-S", "-B", str(host / "bin/ecos"), "--version"],
            cwd=host, capture_output=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallerError(f"cannot start the installed ECOS CLI: {exc}") from exc
    if result.returncode or result.stdout.strip() != f"ecos {version}".encode("ascii"):
        raise InstallerError(f"installed launcher failed to report ecos {version}")
