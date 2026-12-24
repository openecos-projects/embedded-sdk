#!/usr/bin/env python3
"""Run all CLI tests or named unittest cases with disposable user settings."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from unittest import TestCase


SDK_ROOT = Path(__file__).resolve().parents[1]


def isolated_environment(workspace: Path) -> dict[str, str]:
    """Build a child environment without modifying the caller or inheriting SDK paths."""
    root = workspace.resolve(strict=True)
    if not root.is_dir() or root in (Path.home().resolve(), Path(root.anchor)):
        raise ValueError(f"test workspace must be a disposable directory: {root}")
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("ECOS_") and key not in ("BASH_ENV", "ENV", "ZDOTDIR")
    }
    environment.update(
        HOME=str(root),
        USERPROFILE=str(root),
        APPDATA=str(root / "roaming"),
        LOCALAPPDATA=str(root / "local"),
        XDG_CONFIG_HOME=str(root / ".config"),
        XDG_DATA_HOME=str(root / ".local/share"),
        XDG_CACHE_HOME=str(root / ".cache"),
        XDG_STATE_HOME=str(root / ".local/state"),
        ECOS_HOST_PREFIX=str(root / "host"),
        ECOS_SDK_REGISTRY=str(root / "sdks.json"),
        ECOS_USER_BSP_ROOT=str(root / "bsp"),
        PYTHONDONTWRITEBYTECODE="1",
    )
    return environment


def isolate_user(case: TestCase) -> Path:
    """Protect installer tests even when invoked directly outside the suite runner."""
    from unittest.mock import patch

    temporary = tempfile.TemporaryDirectory()
    case.addCleanup(temporary.cleanup)
    root = Path(temporary.name).resolve()
    changes = patch.dict(os.environ, isolated_environment(root), clear=True)
    changes.start()
    case.addCleanup(changes.stop)
    return root


def suite_environment(workspace: Path) -> dict[str, str]:
    environment = isolated_environment(workspace)
    host_prefix = Path(environment["ECOS_HOST_PREFIX"])
    python_paths = [
        str(SDK_ROOT / "tools/ecos_cli/src"), str(host_prefix / "lib/ecos/python"),
    ]
    if environment.get("PYTHONPATH"):
        python_paths.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(python_paths)
    host_paths = [
        str(host_prefix / "lib/ecos/host/cmake/data/bin"),
        str(host_prefix / "lib/ecos/host/bin"),
        str(host_prefix / "lib/ecos/host/Scripts"),
    ]
    environment["PATH"] = os.pathsep.join([*host_paths, environment.get("PATH", "")])
    return environment


def run_tests(workspace: Path, *names: str) -> None:
    environment = suite_environment(workspace)
    tests = SDK_ROOT / "tools/ecos_cli/tests"
    args = names or ("discover", "-s", str(tests))
    path = os.pathsep.join([str(tests), environment["PYTHONPATH"]])
    subprocess.run(
        [sys.executable, "-m", "unittest", *args, "-q"], cwd=SDK_ROOT,
        env={**environment, "PYTHONPATH": path}, check=True,
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ecos-tests-") as directory:
        try:
            run_tests(Path(directory), *sys.argv[1:])
        except subprocess.CalledProcessError as error:
            raise SystemExit(error.returncode) from error
