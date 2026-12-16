"""Cross-platform installer for the ECOS Embedded SDK."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional, Sequence

from . import __version__
from . import completion
from . import dependencies
from . import host_cli
from . import managed_tools
from . import sdk_manifest
from . import toolchain
from . import user_bsp
from .host_cli import InstallerError
from .progress import ConsoleProgress
from .sdk_registry import (
    SdkRegistrationConflict,
    SdkRegistrationNotFound,
    SdkRegistry,
    SdkRegistryError,
)


INSTALL_SCHEMA_VERSION = "1.0"
ProgressCallback = Callable[[str], None]
SHELL_CONFIG_BEGIN = "# >>> ECOS SDK >>>"
SHELL_CONFIG_END = "# <<< ECOS SDK <<<"
COMPLETION_RELATIVE_ROOT = Path("share") / "ecos" / "completions"
HOST_LAUNCH_RELATIVE_PATH = host_cli.LAUNCH_DESCRIPTOR
PYTHON_DEPENDENCY_RELATIVE_ROOT = dependencies.PYTHON_DEPENDENCY_RELATIVE_ROOT
PYTHON_DEPENDENCY_MARKER = dependencies.PYTHON_DEPENDENCY_MARKER
PYTHON_DEPENDENCIES = dependencies.PYTHON_DEPENDENCIES
HOST_DEPENDENCY_RELATIVE_ROOT = dependencies.HOST_DEPENDENCY_RELATIVE_ROOT
HOST_DEPENDENCY_MARKER = dependencies.HOST_DEPENDENCY_MARKER
HOST_TOOL_DEPENDENCIES = dependencies.HOST_TOOL_DEPENDENCIES
HOST_TOOL_PACKAGES = dependencies.HOST_TOOL_PACKAGES

PYTHON_PACKAGE_IGNORE = shutil.ignore_patterns(
    "__pycache__", "*.pyc", "*.pyo", "build", "dist", "*.egg-info"
)

INSTALLED_ECOS_LAUNCHER = '''#!/usr/bin/env python3
"""Installed ECOS Python CLI launcher."""

import os
import sys
from pathlib import Path


HOST_ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("ECOS_HOST_PREFIX", str(HOST_ROOT))
SOURCE_ROOT = HOST_ROOT / "lib" / "ecos" / "cli"
DEPENDENCY_ROOT = HOST_ROOT / "lib" / "ecos" / "python"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))
if str(DEPENDENCY_ROOT) not in sys.path:
    sys.path.insert(0, str(DEPENDENCY_ROOT))

from ecos_cli.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
'''


class PythonDependencyError(InstallerError):
    """The SDK's private Python dependencies could not be installed."""


class HostDependencyError(InstallerError):
    """The SDK's host build dependencies could not be installed."""


def default_install_base(
    *,
    environ: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
    platform_name: Optional[str] = None,
) -> Path:
    env = os.environ if environ is None else environ
    home_root = (home or Path.home()).expanduser()
    host = platform_name or sys.platform
    if host == "win32":
        base = Path(env.get("LOCALAPPDATA", home_root / "AppData" / "Local"))
        return base / "ECOS" / "SDKs"
    if host == "darwin":
        return home_root / "Library" / "Application Support" / "ECOS" / "SDKs"
    base = Path(env.get("XDG_DATA_HOME", home_root / ".local" / "share"))
    return base / "ecos" / "sdk"


def versioned_install_path(install_base: Path, sdk_version: str) -> Path:
    base = install_base.expanduser().resolve()
    if base == Path(base.anchor):
        raise InstallerError(f"refusing to use filesystem root as install prefix: {base}")
    if not sdk_manifest.SDK_VERSION_PATTERN.fullmatch(sdk_version):
        raise InstallerError(f"invalid SDK version for installation path: {sdk_version!r}")
    return base / sdk_version


def result_envelope(
    status: str,
    data: Any,
    diagnostics: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    return {
        "cli_version": __version__,
        "schema_version": INSTALL_SCHEMA_VERSION,
        "command": "sdk.install",
        "status": status,
        "data": data,
        "diagnostics": diagnostics or [],
    }


def validate_layout(sdk_root: Path, prefix: Path) -> None:
    sdk_root = sdk_root.resolve()
    prefix = prefix.expanduser().resolve()
    filesystem_root = Path(prefix.anchor)
    if prefix == filesystem_root:
        raise InstallerError(f"refusing to install into filesystem root: {prefix}")
    if prefix == sdk_root or sdk_root in prefix.parents or prefix in sdk_root.parents:
        raise InstallerError(
            f"installation prefix must not overlap the SDK source tree: {prefix}"
        )

    try:
        _, manifest = sdk_manifest.validate_sdk_root(sdk_root)
        release_paths = sdk_manifest.release_paths(manifest)
    except sdk_manifest.SdkManifestError as exc:
        raise InstallerError(str(exc)) from exc

    missing = [relative for relative in release_paths if not (sdk_root / relative).exists()]
    if missing:
        raise InstallerError(
            f"SDK source tree is incomplete; missing: {', '.join(sorted(missing))}"
        )


def installation_plan(
    sdk_root: Path, prefix: Path, host_prefix: Optional[Path] = None,
    *, mode: str = "release",
) -> dict[str, Any]:
    host_root = (host_prefix or dependencies.default_host_prefix()).expanduser().resolve()
    if mode not in {"development", "release"}:
        raise InstallerError(f"unsupported SDK installation mode: {mode}")
    release_paths = (
        sdk_manifest.release_paths(sdk_manifest.load_manifest(sdk_root))
        if mode == "release" else ()
    )
    copies = [
        {"source": str(sdk_root / relative), "destination": str(prefix / relative)}
        for relative in release_paths
    ]
    return {
        "sdk_root": str(sdk_root),
        "prefix": str(prefix),
        "host_prefix": str(host_root),
        "copies": copies,
        "preserved": [],
        "launchers": [str(host_root / "bin" / "ecos"), str(host_root / "bin" / "ecos.cmd")],
        "completions": [
            str(host_root / COMPLETION_RELATIVE_ROOT / filename)
            for filename in completion.COMPLETION_FILENAMES.values()
        ],
        "python_dependencies": {
            "root": str(host_root / PYTHON_DEPENDENCY_RELATIVE_ROOT),
            "packages": list(PYTHON_DEPENDENCIES),
            "installation": None,
        },
        "host_dependencies": {
            "root": str(host_root / HOST_DEPENDENCY_RELATIVE_ROOT),
            "bin": str(dependencies.host_dependency_bin(host_root)),
            "paths": [
                str(path) for path in dependencies.host_dependency_paths(host_root)
            ],
            "packages": list(HOST_TOOL_PACKAGES),
            "tools": [item["name"] for item in HOST_TOOL_DEPENDENCIES],
            "installation": None,
        },
    }


def _remove_managed_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def replace_tree(
    source: Path,
    destination: Path,
    *,
    ignore: Optional[Callable[[str, list[str]], set[str]]] = None,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f".{destination.name}.install-", dir=destination.parent
    ) as temporary:
        staged = Path(temporary) / destination.name
        shutil.copytree(source, staged, symlinks=True, ignore=ignore)
        _remove_managed_path(destination)
        staged.replace(destination)


def replace_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=f".{destination.name}.install-",
        dir=destination.parent,
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    try:
        shutil.copy2(source, temporary_path)
        _remove_managed_path(destination)
        temporary_path.replace(destination)
    finally:
        temporary_path.unlink(missing_ok=True)


def _copy_user_bsp(source: Path, destination: Path) -> None:
    if not source.is_dir():
        return
    for path in sorted(source.rglob("*")):
        target = destination / path.relative_to(source)
        if path.is_symlink():
            link = os.readlink(path)
            if target.is_symlink() and os.readlink(target) == link:
                continue
            if target.exists() or target.is_symlink():
                raise InstallerError(f"user BSP migration conflict: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(link, target_is_directory=path.is_dir())
        elif path.is_dir():
            if target.exists() and not target.is_dir():
                raise InstallerError(f"user BSP migration conflict: {target}")
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            if target.exists():
                if not target.is_file() or target.read_bytes() != path.read_bytes():
                    raise InstallerError(f"user BSP migration conflict: {target}")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)


INSTALL_MARKER = ".ecos-install.json"


def _tree_inventory(root: Path) -> dict[str, dict[str, str]]:
    files: dict[str, dict[str, str]] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if relative == INSTALL_MARKER:
            continue
        if path.is_symlink():
            resolved = path.resolve(strict=False)
            if resolved != root and root not in resolved.parents:
                raise InstallerError(f"SDK installation contains an escaping symlink: {path}")
            files[relative] = {"kind": "symlink", "target": os.readlink(path)}
        elif path.is_file():
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            files[relative] = {"kind": "file", "sha256": digest.hexdigest()}
    return files


def _inventory_digest(files: dict[str, dict[str, str]]) -> str:
    content = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def _copy_sdk_files(sdk_root: Path, staging: Path, paths: tuple[str, ...]) -> None:
    generated_ignore = shutil.ignore_patterns(
        ".git", "__pycache__", "*.pyc", "*.pyo", "build", "dist", "*.egg-info"
    )

    exclusions = sdk_manifest.release_excludes(sdk_manifest.load_manifest(sdk_root))

    def ignore_generated(directory: str, names: list[str]) -> set[str]:
        ignored = generated_ignore(directory, names)
        for name in names:
            relative = (Path(directory) / name).relative_to(sdk_root).as_posix()
            if any(relative == excluded or relative.startswith(f"{excluded}/")
                   for excluded in exclusions):
                ignored.add(name)
        return ignored

    for relative in paths:
        source = sdk_root / relative
        destination = staging / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, destination, symlinks=True, ignore=ignore_generated)
        else:
            shutil.copy2(source, destination)


def install_sdk_core(
    sdk_root: Path,
    prefix: Path,
    progress: Optional[ProgressCallback] = None,
    *,
    host_prefix: Optional[Path] = None,
) -> dict[str, Any]:
    sdk_root = sdk_root.resolve()
    prefix = prefix.expanduser().resolve()
    validate_layout(sdk_root, prefix)
    _, identity = sdk_manifest.validate_sdk_root(sdk_root)
    if identity["channel"] != "release":
        raise InstallerError("SDK release installation requires channel 'release'")
    paths = sdk_manifest.release_paths(identity)
    host_root = (host_prefix or dependencies.default_host_prefix()).expanduser().resolve()
    _copy_user_bsp(
        prefix / "boards" / "UserBSP",
        user_bsp.default_root(),
    )
    prefix.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{prefix.name}.stage-", dir=prefix.parent))
    try:
        if progress:
            progress(f"Staging SDK {identity['sdk_version']}")
        _copy_sdk_files(sdk_root, staging, paths)
        files = _tree_inventory(staging)
        digest = _inventory_digest(files)
        marker = {
            "sdk_id": identity["sdk_id"],
            "sdk_version": identity["sdk_version"],
            "digest": digest,
            "files": files,
        }
        (staging / INSTALL_MARKER).write_text(
            json.dumps(marker, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        state = "installed"
        if prefix.exists() or prefix.is_symlink():
            if not prefix.is_dir() or prefix.is_symlink():
                raise InstallerError(f"SDK version path is not a regular directory: {prefix}")
            try:
                installed = json.loads(
                    (prefix / INSTALL_MARKER).read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError) as exc:
                raise InstallerError(
                    f"SDK version {prefix} has no valid installation marker; "
                    "uninstall it explicitly before installing this version"
                ) from exc
            if (
                not isinstance(installed, dict)
                or installed.get("sdk_id") != marker["sdk_id"]
                or installed.get("sdk_version") != marker["sdk_version"]
                or installed.get("digest") != digest
                or installed.get("files") != files
                or _tree_inventory(prefix) != files
            ):
                raise InstallerError(
                    f"SDK version {prefix} has different content; "
                    "uninstall it explicitly before installing this version"
                )
            state = "reused"
        else:
            staging.replace(prefix)
        result = installation_plan(sdk_root, prefix, host_root)
        result["sdk_installation"] = {"state": state, "digest": digest, "files": len(files)}
        return result
    except OSError as exc:
        raise InstallerError(f"cannot stage SDK version {prefix}: {exc}") from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging)


@contextmanager
def sdk_registration_transaction(
    registry: SdkRegistry, deployment: dict[str, Any]
) -> Iterator[None]:
    """Keep reused SDKs and roll back only our own new files if registration fails."""
    try:
        yield
    except BaseException as exc:
        try:
            rollback_sdk_installation(registry, deployment)
        except (OSError, SdkRegistryError, InstallerError) as rollback_error:
            raise InstallerError(
                f"installation failed ({exc}), could not roll back "
                f"{deployment['prefix']}: {rollback_error}"
            ) from exc
        raise


def rollback_sdk_installation(registry: SdkRegistry, core_result: dict[str, Any]) -> None:
    """Remove a newly published SDK only if no registration or user files were added."""
    installation = core_result["sdk_installation"]
    if installation["state"] != "installed":
        return
    root = Path(core_result["prefix"])
    with registry._lock():
        state = registry.load()
        if any(Path(entry["root"]).resolve() == root for entry in state["sdks"].values()):
            raise InstallerError(f"keeping SDK now referenced by a registration: {root}")
        if root.is_symlink() or root.resolve() != root or not root.is_dir():
            raise InstallerError(f"cannot roll back changed SDK path: {root}")
        marker_path = root / INSTALL_MARKER
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise InstallerError(f"cannot verify SDK during rollback: {root}") from exc
        files = _tree_inventory(root)
        if (
            marker_path.is_symlink()
            or not isinstance(marker, dict)
            or marker.get("sdk_version") != root.name
            or marker.get("digest") != installation["digest"]
            or marker.get("files") != files
            or _inventory_digest(files) != installation["digest"]
        ):
            raise InstallerError(f"keeping modified SDK after failed installation: {root}")
        staged = root.with_name(f".{root.name}.rollback-{uuid.uuid4().hex}")
        root.replace(staged)
    shutil.rmtree(staged)


def _release_uninstall_plan(
    registry: SdkRegistry, state: dict[str, Any], name: str, *,
    projects: Sequence[Path] = (), allow_pinned: bool = False,
) -> dict[str, Any]:
    from .project_index import project_references

    entry = state["sdks"].get(name)
    if entry is None:
        raise SdkRegistrationNotFound(f"SDK registration does not exist: {name}")
    if entry["kind"] != "release" or entry["channel"] != "release":
        raise InstallerError(f"SDK registration {name!r} is not a release installation")
    root = Path(entry["root"]).expanduser()
    if (root.is_symlink() or not root.is_dir() or root.resolve() != root
            or root.name != entry["sdk_version"] or (root / INSTALL_MARKER).is_symlink()):
        raise InstallerError(f"SDK release path is missing or unsafe: {root}")
    for other_name, other_entry in state["sdks"].items():
        if other_name != name and Path(other_entry["root"]).expanduser().resolve() == root:
            raise InstallerError(
                f"SDK release {root} is also registered as {other_name!r}"
            )
    try:
        marker = json.loads((root / INSTALL_MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise InstallerError(f"SDK release has no valid installation marker: {root}") from exc
    try:
        files = _tree_inventory(root)
    except OSError as exc:
        raise InstallerError(f"cannot inspect SDK release {root}: {exc}") from exc
    digest = _inventory_digest(files)
    if (
        not isinstance(marker, dict)
        or marker.get("sdk_id") != entry["sdk_id"]
        or marker.get("sdk_version") != entry["sdk_version"]
        or marker.get("digest") != digest
        or marker.get("files") != files
        or (entry.get("digest") is not None and entry["digest"] != digest)
    ):
        raise InstallerError(f"SDK release content has changed; refusing to uninstall: {root}")
    pinned, rollback, unknown = project_references(registry, name, entry, projects)
    blockers = []
    if state["active"] == name:
        blockers.append("This SDK is active. Run 'ecos sdk use NAME' to switch first.")
    if not allow_pinned:
        for reason, paths in (
            ("Pinned projects", pinned), ("Project rollback requires this SDK", rollback),
            ("Cannot verify projects", unknown),
        ):
            if paths:
                blockers.append(
                    f"{reason}: {', '.join(paths)}. Review these projects before "
                    "using --allow-pinned."
                )
    return {
        "name": name,
        "root": str(root),
        "registry": str(registry.path),
        "digest": digest,
        "files": len(files),
        "active": state["active"] == name,
        "blocked": bool(blockers),
        "blockers": blockers,
        "pinned_projects": pinned,
        "rollback_projects": rollback,
        "unverified_projects": unknown,
    }


def uninstall_sdk_release(
    registry: SdkRegistry, name: str, *, dry_run: bool = False,
    projects: Sequence[Path] = (), allow_pinned: bool = False,
) -> dict[str, Any]:
    if dry_run:
        return {
            **_release_uninstall_plan(
                registry, registry.load(), name, projects=projects, allow_pinned=allow_pinned
            ),
            "dry_run": True,
            "changed": False,
        }

    try:
        with registry._lock():
            state = registry.load()
            plan = _release_uninstall_plan(
                registry, state, name, projects=projects, allow_pinned=allow_pinned
            )
            if plan["blocked"]:
                raise InstallerError(" ".join(plan["blockers"]))
            root = Path(plan["root"])
            staged = root.with_name(f".{root.name}.uninstall-{uuid.uuid4().hex}")
            try:
                root.replace(staged)
                del state["sdks"][name]
                registry._write(state)
            except BaseException:
                if staged.exists() and not os.path.lexists(root):
                    staged.replace(root)
                raise
    except OSError as exc:
        raise InstallerError(f"cannot uninstall SDK release {name!r}: {exc}") from exc
    try:
        shutil.rmtree(staged)
    except OSError as exc:
        raise InstallerError(
            f"SDK registration was removed, but files remain at {staged}: {exc}"
        ) from exc
    return {**plan, "dry_run": False, "changed": True}


def _cli_paths() -> tuple[Path, ...]:
    return (
        host_cli.PACKAGE,
        *(COMPLETION_RELATIVE_ROOT / name for name in completion.COMPLETION_FILENAMES.values()),
        Path("bin/ecos"), Path("bin/ecos.cmd"), HOST_LAUNCH_RELATIVE_PATH,
    )


def installed_cli_version(host_prefix: Path) -> Optional[str]:
    current = host_cli.installed_identity(host_prefix.expanduser().resolve())
    return current[0] if current is not None else None


def plan_host_cli(
    sdk_root: Path,
    host_prefix: Path,
    *,
    no_activate: bool = False,
    allow_cli_downgrade: bool = False,
) -> dict[str, Any]:
    """Plan the shared CLI independently of the SDK registration and version number."""
    if no_activate and allow_cli_downgrade:
        raise InstallerError("--allow-cli-downgrade cannot be used with --no-activate")
    host = host_prefix.expanduser().resolve()
    required = sdk_manifest.load_manifest(sdk_root)["cli_compatibility"]
    source = sdk_root / "tools/ecos_cli/src/ecos_cli"
    incoming = host_cli.identity(source)
    host_cli.validate_paths(host, _cli_paths())
    previous = host_cli.previous_files(host, _cli_paths())
    current = host_cli.installed_identity(host, previous)
    if current is None and any(
        previous[path] is not None if previous else (host / path).exists()
        for path in _cli_paths()
    ):
        raise InstallerError(f"refusing to overwrite unmanaged CLI files at {host}")
    for label, identity in (("incoming", incoming), ("installed", current)):
        if identity is None:
            continue
        if (
            host_cli.version_key(identity[0])[0] != required["major"]
            or identity[1] != required["schema_version"]
        ):
            raise InstallerError(
                f"{label} CLI {identity[0]} (schema {identity[1]}) is incompatible with "
                f"the SDK's CLI requirement {required}; use another --host-prefix"
            )
    if current is None:
        action = "install"
    elif no_activate:
        action = "keep"
    elif host_cli.version_key(incoming[0]) < host_cli.version_key(current[0]):
        action = "downgrade" if allow_cli_downgrade else "keep"
    elif incoming == current:
        action = "refresh"
    else:
        action = "upgrade"
    return {
        "action": action,
        **({"recovery_pending": True} if previous else {}),
        "installed_version": current[0] if current else None,
        "incoming_version": incoming[0],
        "root": str(host),
        "package": str(host / host_cli.PACKAGE),
        "launcher": str(host / "bin/ecos"),
    }


@contextmanager
def _publish_cli(
    sdk_root: Path,
    host: Path,
    plan: dict[str, Any],
    *,
    no_activate: bool = False,
    allow_cli_downgrade: bool = False,
    install_python: bool = False,
    force: bool = False,
    progress: Optional[ProgressCallback] = None,
) -> Iterator[Optional[dict[str, Any]]]:
    host.mkdir(parents=True, exist_ok=True)
    with host_cli.installation_lock(host):
        if plan != plan_host_cli(
            sdk_root, host, no_activate=no_activate, allow_cli_downgrade=allow_cli_downgrade,
        ):
            raise InstallerError("host CLI installation plan changed; retry the installation")
        if plan.get("recovery_pending"):
            host_cli.recover(host, _cli_paths())
        if plan["action"] == "keep":
            yield {"state": "preserved", "root": str(host / PYTHON_DEPENDENCY_RELATIVE_ROOT)}
            return
        with tempfile.TemporaryDirectory(prefix=".ecos-cli-stage-", dir=host) as directory:
            staged = Path(directory)
            source = sdk_root / "tools/ecos_cli/src/ecos_cli"
            shutil.copytree(source, staged / host_cli.PACKAGE, ignore=PYTHON_PACKAGE_IGNORE)
            install_completion_files(staged)
            install_launchers(staged, host_root=host)
            files = _cli_paths()
            python_result = None
            if install_python:
                destination = host / PYTHON_DEPENDENCY_RELATIVE_ROOT
                host_cli.validate_paths(host, (PYTHON_DEPENDENCY_RELATIVE_ROOT,))
                if not force and _validate_python_dependencies(destination):
                    python_result = {
                        "state": "reused", "root": str(destination),
                        "packages": list(PYTHON_DEPENDENCIES),
                    }
                else:
                    python_result = install_python_dependencies(
                        staged, force=True, progress=progress,
                    )
                    python_result["root"] = str(destination)
                    files += (PYTHON_DEPENDENCY_RELATIVE_ROOT,)
            with host_cli.publish(host, staged, files):
                yield python_result


def install_host_cli(
    sdk_root: Path, host_prefix: Path, *, expected_plan: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    """Publish the host CLI only, without installing or activating an SDK."""
    plan = expected_plan if expected_plan is not None else plan_host_cli(sdk_root, host_prefix)
    with _publish_cli(sdk_root, host_prefix.expanduser().resolve(), plan):
        return plan


def install_launchers(prefix: Path, *, host_root: Optional[Path] = None) -> None:
    bin_dir = prefix / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    launcher = bin_dir / "ecos"
    with launcher.open("w", encoding="utf-8", newline="\n") as launcher_file:
        launcher_file.write(INSTALLED_ECOS_LAUNCHER)
    launcher.chmod(
        launcher.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    )
    python_executable = str(Path(sys.executable).resolve())
    cmd_launcher = bin_dir / "ecos.cmd"
    with cmd_launcher.open("w", encoding="utf-8", newline="") as cmd_file:
        cmd_file.write(f'@echo off\r\n"{python_executable}" "%~dp0ecos" %*\r\n')
    launch_descriptor = prefix / HOST_LAUNCH_RELATIVE_PATH
    launch_descriptor.parent.mkdir(parents=True, exist_ok=True)
    launch_descriptor.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "python_executable": python_executable,
                "script": str(((host_root or prefix) / "bin/ecos").resolve()),
            },
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )


def install_completion_files(prefix: Path) -> dict[str, str]:
    destination = prefix / COMPLETION_RELATIVE_ROOT
    destination.mkdir(parents=True, exist_ok=True)
    installed: dict[str, str] = {}
    for shell, filename in completion.COMPLETION_FILENAMES.items():
        path = destination / filename
        with path.open("w", encoding="utf-8", newline="\n") as completion_file:
            completion_file.write(completion.generate(shell))
        installed[shell] = str(path)
    return installed


def _python_dependency_identity() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "python_executable": str(Path(sys.executable).resolve()),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}",
        "packages": list(PYTHON_DEPENDENCIES),
    }


def _validate_python_dependencies(root: Path) -> bool:
    marker_path = root / PYTHON_DEPENDENCY_MARKER
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if marker != _python_dependency_identity():
        return False
    command = (
        "import sys; "
        "sys.path.insert(0, sys.argv[1]); "
        "import kconfiglib, menuconfig, serial, yaml, jsonschema; "
        "raise SystemExit(0 if "
        "yaml.__version__ == '6.0.3' and serial.__version__ == '3.5' else 1)"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", command, str(root)],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _install_python_packages(destination: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--no-warn-script-location",
        "--only-binary=:all:",
        "--target",
        str(destination),
        *PYTHON_DEPENDENCIES,
    ]
    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise PythonDependencyError(
            "cannot install the SDK's private Python dependencies with "
            f"{sys.executable}: {detail}"
        ) from exc
    except OSError as exc:
        raise PythonDependencyError(
            f"cannot run pip with {sys.executable}: {exc}"
        ) from exc


def install_python_dependencies(
    prefix: Path,
    *,
    force: bool = False,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    destination = prefix / PYTHON_DEPENDENCY_RELATIVE_ROOT
    if not force and _validate_python_dependencies(destination):
        return {
            "state": "reused",
            "root": str(destination),
            "packages": list(PYTHON_DEPENDENCIES),
        }

    if progress:
        progress("Installing Python CLI dependencies")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".python-dependencies.install-", dir=destination.parent
    ) as temporary:
        staged = Path(temporary) / destination.name
        _install_python_packages(staged)
        marker = _python_dependency_identity()
        (staged / PYTHON_DEPENDENCY_MARKER).write_text(
            json.dumps(marker, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        if not _validate_python_dependencies(staged):
            raise PythonDependencyError(
                "installed Python dependencies failed validation"
            )
        _remove_managed_path(destination)
        staged.replace(destination)

    return {
        "state": "installed",
        "root": str(destination),
        "packages": list(PYTHON_DEPENDENCIES),
    }


def _host_dependency_identity() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "python_executable": str(Path(sys.executable).resolve()),
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}",
        "packages": list(HOST_TOOL_PACKAGES),
    }


def _validate_host_dependencies(root: Path) -> bool:
    marker_path = root / HOST_DEPENDENCY_MARKER
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if marker != _host_dependency_identity():
        return False
    for item in HOST_TOOL_DEPENDENCIES:
        executable = dependencies.managed_host_tool(root, item["name"])
        if executable is None:
            return False
        probe = dependencies.probe_host_tool(executable, item["minimum_version"])
        if not probe["valid"]:
            return False
    return True


def _install_host_packages(destination: Path) -> None:
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--disable-pip-version-check",
        "--no-input",
        "--no-warn-script-location",
        "--only-binary=:all:",
        "--target",
        str(destination),
        *HOST_TOOL_PACKAGES,
    ]
    try:
        subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise HostDependencyError(
            "cannot install the SDK's CMake/Ninja dependencies with "
            f"{sys.executable}: {detail}"
        ) from exc
    except OSError as exc:
        raise HostDependencyError(
            f"cannot run pip for the SDK's CMake/Ninja dependencies with "
            f"{sys.executable}: {exc}"
        ) from exc


def _host_dependency_result(prefix: Path, state: str) -> dict[str, Any]:
    root = dependencies.host_dependency_root(prefix)
    tools: dict[str, str] = {}
    for item in HOST_TOOL_DEPENDENCIES:
        executable = dependencies.managed_host_tool(root, item["name"])
        if executable is None:
            raise HostDependencyError(
                f"installed host dependency is missing: {item['name']}"
            )
        tools[item["name"]] = str(executable)
    return {
        "state": state,
        "root": str(root),
        "bin": str(dependencies.host_dependency_bin(prefix)),
        "paths": [
            str(path) for path in dependencies.host_dependency_paths(prefix)
        ],
        "packages": list(HOST_TOOL_PACKAGES),
        "tools": tools,
    }


def install_host_dependencies(
    prefix: Path,
    *,
    force: bool = False,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Install the pinned CMake and Ninja wheels into an SDK-local root."""

    destination = prefix / HOST_DEPENDENCY_RELATIVE_ROOT
    if not force and _validate_host_dependencies(destination):
        return _host_dependency_result(prefix, "reused")

    if progress:
        progress("Installing CMake/Ninja host dependencies")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".host-dependencies.install-", dir=destination.parent
    ) as temporary:
        staged = Path(temporary) / destination.name
        _install_host_packages(staged)
        (staged / HOST_DEPENDENCY_MARKER).write_text(
            json.dumps(_host_dependency_identity(), indent=2) + "\n",
            encoding="utf-8",
        )
        if not _validate_host_dependencies(staged):
            raise HostDependencyError(
                "installed CMake/Ninja dependencies failed validation"
            )
        _remove_managed_path(destination)
        staged.replace(destination)

    return _host_dependency_result(prefix, "installed")


def detect_shell(requested: str) -> str:
    if requested != "auto":
        return requested
    if os.name == "nt":
        return "powershell"
    shell_name = Path(os.environ.get("SHELL", "bash")).name.lower()
    aliases = {
        "bash": "bash",
        "zsh": "zsh",
        "fish": "fish",
        "pwsh": "powershell",
        "powershell": "powershell",
        "powershell.exe": "powershell",
    }
    return aliases.get(shell_name, "bash")


def _powershell_profile(home: Path, query_runtime: bool) -> Path:
    if query_runtime:
        executable = shutil.which("pwsh") or shutil.which("powershell")
        if executable:
            try:
                result = subprocess.run(
                    [executable, "-NoProfile", "-Command", "$PROFILE.CurrentUserCurrentHost"],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                configured = result.stdout.strip()
                if configured:
                    return Path(configured).expanduser()
            except (OSError, subprocess.SubprocessError):
                pass
    return home / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"


def shell_config_path(shell: str, home: Optional[Path] = None) -> Optional[Path]:
    if shell == "none":
        return None
    home_root = (home or Path.home()).expanduser()
    paths = {
        "bash": home_root / ".bashrc",
        "zsh": home_root / ".zshrc",
        "fish": home_root / ".config" / "fish" / "config.fish",
    }
    if shell == "powershell":
        return _powershell_profile(home_root, query_runtime=home is None)
    try:
        return paths[shell]
    except KeyError as exc:
        raise InstallerError(f"unsupported shell: {shell}") from exc


def _fish_quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def shell_configuration_block(prefix: Path, shell: str) -> str:
    prefix = prefix.expanduser().resolve()
    completion_file = prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]
    bin_dir = str(prefix / "bin")
    host_bin_dir = str(dependencies.host_dependency_bin(prefix))
    cmake_bin_dir = str(dependencies.host_dependency_paths(prefix)[0])
    legacy_sdk_home = str(toolchain.legacy_prefix().expanduser().resolve())
    migrate_legacy_environment = prefix.expanduser().resolve() != Path(legacy_sdk_home)
    if shell in {"bash", "zsh"}:
        lines = [
            f"_ecos_sdk_bin={shlex.quote(bin_dir)}",
            f"_ecos_sdk_host_bin={shlex.quote(host_bin_dir)}",
            f"_ecos_sdk_cmake_bin={shlex.quote(cmake_bin_dir)}",
            "_ecos_sdk_path_remainder=$(",
            "    IFS=:",
            "    set -f",
            "    _ecos_sdk_filtered_path=",
            "    for _ecos_sdk_path_entry in ${PATH-}; do",
            "        case \"$_ecos_sdk_path_entry\" in",
            '            "$_ecos_sdk_bin"|"$_ecos_sdk_host_bin"|"$_ecos_sdk_cmake_bin") ;;',
            "            *) _ecos_sdk_filtered_path=\"${_ecos_sdk_filtered_path}${_ecos_sdk_filtered_path:+:}${_ecos_sdk_path_entry}\" ;;",
            "        esac",
            "    done",
            "    printf '%s' \"$_ecos_sdk_filtered_path\"",
            ")",
            'if [ -n "$_ecos_sdk_path_remainder" ]; then',
            '    PATH="$_ecos_sdk_bin:$_ecos_sdk_cmake_bin:$_ecos_sdk_host_bin:$_ecos_sdk_path_remainder"',
            'else',
            '    PATH="$_ecos_sdk_bin:$_ecos_sdk_cmake_bin:$_ecos_sdk_host_bin"',
            'fi',
            "export PATH",
            "unset _ecos_sdk_bin _ecos_sdk_host_bin _ecos_sdk_cmake_bin _ecos_sdk_path_remainder _ecos_sdk_filtered_path _ecos_sdk_path_entry",
        ]
        if migrate_legacy_environment:
            lines.extend(
                [
                    f'if [ "${{ECOS_SDK_HOME-}}" = {shlex.quote(legacy_sdk_home)} ]; then',
                    "    unset ECOS_SDK_HOME",
                    "fi",
                ]
            )
        if shell == "zsh":
            lines.extend(
                [
                    "autoload -Uz compinit",
                    "(( $+functions[compdef] )) || compinit",
                ]
            )
        lines.append(f"source {shlex.quote(str(completion_file))}")
        return "\n".join(lines)
    if shell == "fish":
        lines = [
            f"fish_add_path {_fish_quote(bin_dir)} {_fish_quote(cmake_bin_dir)} {_fish_quote(host_bin_dir)}"
        ]
        if migrate_legacy_environment:
            lines.extend(
                [
                    f"if test \"$ECOS_SDK_HOME\" = {_fish_quote(legacy_sdk_home)}",
                    "    set -e ECOS_SDK_HOME",
                    "end",
                ]
            )
        lines.append(f"source {_fish_quote(str(completion_file))}")
        return "\n".join(lines)
    if shell == "powershell":
        lines = [
            f"$ecosSdkBin = {_powershell_quote(bin_dir)}",
            f"$ecosHostBin = {_powershell_quote(host_bin_dir)}",
            f"$ecosCMakeBin = {_powershell_quote(cmake_bin_dir)}",
            "$ecosPathSeparator = [IO.Path]::PathSeparator",
            "$ecosManagedPaths = @($ecosSdkBin, $ecosCMakeBin, $ecosHostBin)",
            "$ecosCurrentPaths = @($env:PATH -split $ecosPathSeparator | Where-Object { $_ -and ($_ -notin $ecosManagedPaths) })",
            "$env:PATH = ($ecosManagedPaths + $ecosCurrentPaths) -join $ecosPathSeparator",
        ]
        if migrate_legacy_environment:
            lines.extend(
                [
                    f"if ($env:ECOS_SDK_HOME -eq {_powershell_quote(legacy_sdk_home)}) {{",
                    "    Remove-Item Env:ECOS_SDK_HOME",
                    "}",
                ]
            )
        lines.extend(
            [
                f". {_powershell_quote(str(completion_file))}",
                "Remove-Variable ecosSdkBin, ecosHostBin, ecosCMakeBin, ecosPathSeparator, ecosManagedPaths, ecosCurrentPaths -ErrorAction SilentlyContinue",
            ]
        )
        return "\n".join(lines)
    raise InstallerError(f"unsupported shell: {shell}")


def _updated_config_content(existing: str, block: str, path: Path) -> str:
    start = existing.find(SHELL_CONFIG_BEGIN)
    end = existing.find(SHELL_CONFIG_END)
    if (start < 0) != (end < 0) or (start >= 0 and end < start):
        raise InstallerError(f"incomplete ECOS configuration block in {path}")
    managed = f"{SHELL_CONFIG_BEGIN}\n{block.rstrip()}\n{SHELL_CONFIG_END}"
    if start >= 0:
        end += len(SHELL_CONFIG_END)
        return existing[:start] + managed + existing[end:]
    separator = "" if not existing else ("\n" if existing.endswith("\n") else "\n\n")
    return f"{existing}{separator}{managed}\n"


def _remove_legacy_shell_configuration(existing: str, prefix: Path) -> str:
    sdk = str(prefix)
    legacy_lines = {
        f"export PATH={sdk}/bin:$PATH",
        f"export PATH={sdk}/toolchain/riscv/bin:$PATH",
        f"export PATH={sdk}/toolchain/riscv_unknown/bin:$PATH",
        f"export ECOS_SDK_HOME={sdk}",
        f"source {sdk}/bin/ecos-completion.zsh",
    }
    lines = existing.splitlines(keepends=True)
    removed_completion = any(
        line.strip() == f"source {sdk}/bin/ecos-completion.zsh" for line in lines
    )
    filtered = [line for line in lines if line.strip() not in legacy_lines]
    if removed_completion:
        filtered = [
            line for line in filtered if line.strip() != "# ECOS command completion"
        ]
    return "".join(filtered)


def _write_config_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(
        prefix=f".{path.name}.ecos-", dir=path.parent, delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(content.encode("utf-8"))
    try:
        temporary_path.chmod(previous_mode)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def shell_reload_command(path: Path, shell: str) -> str:
    if shell in {"bash", "zsh", "fish"}:
        return f"source {shlex.quote(str(path))}"
    if shell == "powershell":
        return f". {_powershell_quote(str(path))}"
    raise InstallerError(f"unsupported shell: {shell}")


def configure_shell(
    prefix: Path,
    shell: str,
    *,
    home: Optional[Path] = None,
    profile: Optional[Path] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    if shell == "none":
        return {
            "shell": "none",
            "state": "disabled",
            "changed": False,
            "config_file": None,
            "completion_file": None,
            "reload_command": None,
        }
    config_path = (profile or shell_config_path(shell, home)).expanduser().resolve()
    completion_file = prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]
    try:
        existing = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    except UnicodeDecodeError as exc:
        raise InstallerError(f"shell configuration is not UTF-8: {config_path}") from exc
    migrated = (
        _remove_legacy_shell_configuration(existing, prefix)
        if shell in {"bash", "zsh"}
        else existing
    )
    legacy_prefix = toolchain.legacy_prefix().expanduser().resolve()
    if shell in {"bash", "zsh"} and legacy_prefix != prefix:
        migrated = _remove_legacy_shell_configuration(migrated, legacy_prefix)
    updated = _updated_config_content(
        migrated, shell_configuration_block(prefix, shell), config_path
    )
    changed = updated != existing
    if changed and not dry_run:
        _write_config_atomic(config_path, updated)
    return {
        "shell": shell,
        "state": "planned" if dry_run else "configured",
        "changed": changed,
        "config_file": str(config_path),
        "completion_file": str(completion_file),
        "reload_command": shell_reload_command(config_path, shell),
    }


def environment_commands(prefix: Path, shell: str) -> list[str]:
    if shell == "none":
        return []
    bin_dir = str(prefix / "bin")
    host_paths = [str(path) for path in dependencies.host_dependency_paths(prefix)]
    if shell in {"bash", "zsh"}:
        return [
            f"export PATH={shlex.quote(host_paths[1])}:$PATH",
            f"export PATH={shlex.quote(host_paths[0])}:$PATH",
            f"export PATH={shlex.quote(bin_dir)}:$PATH",
            f"source {shlex.quote(str(prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]))}",
        ]
    if shell == "fish":
        return [
            "fish_add_path "
            f"{_fish_quote(bin_dir)} {_fish_quote(host_paths[0])} {_fish_quote(host_paths[1])}",
            f"source {_fish_quote(str(prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]))}",
        ]
    if shell == "powershell":
        managed_paths = ", ".join(
            _powershell_quote(path)
            for path in (bin_dir, host_paths[0], host_paths[1])
        )
        return [
            f"$ecosManagedPaths = @({managed_paths})",
            "$ecosCurrentPaths = @($env:PATH -split [IO.Path]::PathSeparator | "
            "Where-Object { $_ -and ($_ -notin $ecosManagedPaths) })",
            "$env:PATH = ($ecosManagedPaths + $ecosCurrentPaths) -join "
            "[IO.Path]::PathSeparator",
            "Remove-Variable ecosManagedPaths, ecosCurrentPaths "
            "-ErrorAction SilentlyContinue",
            f". {_powershell_quote(str(prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]))}",
        ]
    raise InstallerError(f"unsupported shell format: {shell}")


def _print_cli_plan(plan: dict[str, Any], console: ConsoleProgress) -> None:
    if plan.get("recovery_pending"):
        console.warning("This plan includes recovery of an interrupted CLI installation.")
    console.info(
        f"Host CLI: {plan['action']} "
        f"(installed: {plan['installed_version'] or 'none'}, bundled: {plan['incoming_version']})"
    )


@contextmanager
def _configure_profile(
    host: Path, shell: str, profile: Optional[Path], plan: dict[str, Any],
) -> Iterator[dict[str, Any]]:
    path = Path(plan["config_file"]) if plan["config_file"] else None
    before = path.read_bytes() if path and path.is_file() else None
    result = configure_shell(host, shell, profile=profile)
    if path is None or not result["changed"]:
        yield result
        return
    applied = path.read_bytes()
    try:
        yield result
    except BaseException:
        if path.is_file() and path.read_bytes() == applied:
            if before is None:
                path.unlink()
            else:
                _write_config_atomic(path, before.decode("utf-8"))
        raise


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cli-only", action="store_true",
        help="install only the managed CLI and its Python dependencies, preserving SDK selection",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "development", "release"),
        help="register a checkout or install a versioned release (default: SDK channel)",
    )
    parser.add_argument(
        "--prefix",
        type=Path,
        help="parent directory for versioned SDK installations",
    )
    parser.add_argument(
        "--host-prefix",
        type=Path,
        default=dependencies.default_host_prefix(),
        help="parent for the host-level ecos CLI, Python, and build tools",
    )
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--archive", type=Path, help="install the toolchain from an offline archive")
    parser.add_argument(
        "--wlink-archive",
        type=Path,
        help="install wlink from an offline archive",
    )
    parser.add_argument(
        "--skip-toolchain",
        action="store_true",
        help="skip the cross compiler but install SDK host dependencies",
    )
    parser.add_argument(
        "--skip-wlink",
        action="store_true",
        help="skip the pinned wlink WCH-Link CLI",
    )
    parser.add_argument(
        "--force-toolchain", action="store_true", help="replace an invalid toolchain installation"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="reinstall SDK files, replace its registration, and reinstall the toolchain/wlink",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show the plan without writing or downloading"
    )
    parser.add_argument("--format", choices=("text", "json"), default="text", dest="output_format")
    parser.add_argument(
        "--shell",
        choices=("auto", *completion.SUPPORTED_SHELLS, "none"),
        help="shell profile and completion to configure during installation",
    )
    parser.add_argument(
        "--shell-profile",
        type=Path,
        help="override the shell startup file selected for configuration",
    )
    parser.add_argument(
        "--registry",
        type=Path,
        help="override the user SDK registry path",
    )
    parser.add_argument(
        "--registration-name",
        help="registration name (defaults to the SDK version)",
    )
    parser.add_argument(
        "--no-activate",
        action="store_true",
        help="register the installed SDK without making it globally active",
    )
    parser.add_argument(
        "--allow-cli-downgrade", action="store_true",
        help="explicitly allow an older compatible host CLI to replace the current one",
    )
    parser.add_argument(
        "--replace-registration",
        action="store_true",
        help="replace a conflicting registration with the same name",
    )
    return parser


def _emit_error(
    output_format: str,
    code: str,
    message: str,
    exit_code: int,
    *,
    suggestion: Optional[str] = None,
) -> int:
    item = {"code": code, "severity": "error", "message": message}
    if suggestion:
        item["suggestion"] = suggestion
    if output_format == "json":
        print(json.dumps(result_envelope("error", None, [item]), indent=2, ensure_ascii=False))
    else:
        console = ConsoleProgress()
        console.error(f"[{code}] {message}")
        if suggestion:
            console.info(f"Suggestion: {suggestion}")
    return exit_code


def _print_text(data: dict[str, Any], console: ConsoleProgress) -> None:
    if data["mode"] == "release":
        console.info(f"SDK install base: {data['install_base']}")
        console.info(f"SDK installed at: {data['prefix']}")
    else:
        console.info(f"SDK checkout registered: {data['prefix']}")
    _print_cli_plan(data["host_cli"], console)
    registration = data["registration"]
    console.info(f"SDK version: {registration['entry']['sdk_version']}")
    console.info(f"SDK registration: {registration['name']}")
    console.info(f"Active SDK: {registration['active'] or 'unchanged'}")
    toolchain_result = data.get("toolchain")
    if toolchain_result is None:
        console.info("Toolchain: skipped")
    else:
        installation = toolchain_result["installation"]
        console.info(f"Toolchain: {installation['state']}")
        console.info(f"Compiler: {installation['compiler']['path']}")
    wlink_result = data.get("wlink")
    if wlink_result is None:
        console.info("wlink: skipped")
    elif wlink_result.get("state") == "unsupported":
        console.warning(
            "wlink: unsupported on this host; install it manually and use "
            "--tool/ECOS_WLINK"
        )
    else:
        console.info(f"wlink: {wlink_result.get('state')}")
        if wlink_result.get("executable"):
            console.info(f"wlink executable: {wlink_result['executable']}")
    python_dependencies = data["python_dependencies"]["installation"]
    console.info(f"Python dependencies: {python_dependencies['state']}")
    host_dependencies = data["host_dependencies"]["installation"]
    console.info(f"Host build dependencies: {host_dependencies['state']}")
    for name, path in host_dependencies["tools"].items():
        console.info(f"{name}: {path}")
    configuration = data["environment"]["configuration"]
    if configuration["state"] == "disabled":
        console.warning("Shell environment and completion configuration was disabled.")
    else:
        action = "updated" if configuration["changed"] else "already current"
        console.info(f"Shell configuration {action}: {configuration['config_file']}")
        console.info(f"Reload the current shell: {configuration['reload_command']}")


def main(
    argv: Optional[Sequence[str]] = None, *, sdk_root: Optional[Path] = None
) -> int:
    args = create_parser().parse_args(list(argv) if argv is not None else None)
    source_root = (
        sdk_root.resolve()
        if sdk_root is not None
        else Path(__file__).resolve().parents[4]
    )
    try:
        host_prefix = args.host_prefix.expanduser().resolve()
        if args.cli_only:
            from .cli_bootstrap import run

            return run(args, source_root, host_prefix)

        # Resolve SDK-specific defaults only after checking CLI-only arguments.
        install_base = (args.prefix or default_install_base()).expanduser().resolve()
        shell = detect_shell(args.shell or "auto")
        args.cache_dir = args.cache_dir or toolchain.default_cache_root()
        if args.skip_toolchain and (args.archive or args.force_toolchain):
            raise InstallerError(
                "--archive and --force-toolchain cannot be used with --skip-toolchain"
            )
        if args.skip_wlink and args.wlink_archive:
            raise InstallerError(
                "--wlink-archive cannot be used with --skip-wlink"
            )
        if shell == "none" and args.shell_profile:
            raise InstallerError("--shell-profile cannot be used with --shell none")
        _, sdk_identity = sdk_manifest.validate_sdk_root(source_root)
        mode = sdk_identity["channel"] if args.mode in (None, "auto") else args.mode
        if mode != sdk_identity["channel"]:
            raise InstallerError(
                f"{mode} install mode does not match SDK channel "
                f"{sdk_identity['channel']!r}"
            )
        prefix = (
            versioned_install_path(install_base, sdk_identity["sdk_version"])
            if mode == "release"
            else source_root
        )
        if mode == "release":
            validate_layout(source_root, prefix)
        if host_prefix == source_root or source_root in host_prefix.parents:
            raise InstallerError(
                f"host CLI prefix must not be inside SDK source tree: {host_prefix}"
            )
        if host_prefix == prefix or prefix in host_prefix.parents:
            raise InstallerError(
                f"host CLI prefix must not be inside SDK version directory: {host_prefix}"
            )
        registry = SdkRegistry(args.registry)
        expected_state = registry.load()
        plan_diagnostics: list[dict[str, Any]] = []
        try:
            registration_plan = registry.preview_registration(
                prefix,
                sdk_identity,
                name=args.registration_name,
                kind="release" if mode == "release" else "checkout",
                activate=not args.no_activate,
                replace=args.force or args.replace_registration,
            )
            registration_plan["requires_force"] = False
            registration_plan["conflict"] = None
        except SdkRegistrationConflict as exc:
            if not args.dry_run:
                raise
            registration_plan = registry.preview_registration(
                prefix,
                sdk_identity,
                name=args.registration_name,
                kind="release" if mode == "release" else "checkout",
                activate=not args.no_activate,
                replace=True,
            )
            registration_plan["requires_force"] = True
            registration_plan["conflict"] = str(exc)
            plan_diagnostics.append(
                {
                    "code": "ECOS_SDK_REGISTRATION_CONFLICT",
                    "severity": "warning",
                    "message": str(exc),
                    "suggestion": (
                        "Rerun with --force to reinstall everything, or "
                        "--replace-registration to replace only the registration."
                    ),
                }
            )
        manifest = None
        host = None
        selection = None
        if not args.skip_toolchain:
            manifest = toolchain.load_manifest()
            expected_toolchain = sdk_identity["toolchain"]
            if (
                manifest["id"] != expected_toolchain["id"]
                or manifest["release"] != expected_toolchain["release"]
            ):
                raise InstallerError(
                    "toolchain package does not match SDK manifest requirement"
                )
            host = toolchain.detect_host()
            selection = toolchain.selection_data(manifest, host)
        wlink_selection = None
        if not args.skip_wlink:
            wlink_manifest = managed_tools.load_wlink_manifest()
            wlink_host = toolchain.detect_host()
            wlink_selection = managed_tools.selection_data(
                wlink_manifest, wlink_host
            )
        configuration_plan = configure_shell(
            host_prefix,
            shell,
            profile=args.shell_profile,
            dry_run=True,
        )
        cli_plan = plan_host_cli(
            source_root, host_prefix, no_activate=args.no_activate,
            allow_cli_downgrade=args.allow_cli_downgrade,
        )
        plan = installation_plan(source_root, prefix, host_prefix, mode=mode)
        plan["host_cli"] = cli_plan
        plan.update(
            {
                "mode": mode,
                "install_base": str(install_base) if mode == "release" else None,
                "toolchain": None
                if args.skip_toolchain
                else {
                    "selection": selection,
                    "archive": str(args.archive.expanduser().resolve())
                    if args.archive
                    else None,
                    "installation": None,
                },
                "wlink": None
                if args.skip_wlink
                else {
                    "selection": wlink_selection,
                    "archive": str(args.wlink_archive.expanduser().resolve())
                    if args.wlink_archive
                    else None,
                    "installation": None,
                },
                "dry_run": args.dry_run,
                "force": args.force,
                "registration": registration_plan,
                "environment": {
                    "shell": shell,
                    "commands": environment_commands(host_prefix, shell),
                    "configuration": configuration_plan,
                },
            }
        )
        console = ConsoleProgress(enabled=args.output_format == "text")
        if args.dry_run:
            if args.output_format == "json":
                print(
                    json.dumps(
                        result_envelope("ok", plan, plan_diagnostics),
                        indent=2,
                        ensure_ascii=False,
                    )
                )
            else:
                console.info("Dry run; no files were written and no network request was made.")
                console.info(f"SDK source: {plan['sdk_root']}")
                _print_cli_plan(cli_plan, console)
                if mode == "release":
                    console.info(f"Install base: {plan['install_base']}")
                    console.info(f"Versioned install path: {plan['prefix']}")
                else:
                    console.info(f"Checkout registration: {plan['prefix']}")
                if plan["toolchain"] is None:
                    console.info("Toolchain: skip")
                else:
                    console.info(
                        "Toolchain: "
                        f"{plan['toolchain']['selection']['name']} "
                        f"{plan['toolchain']['selection']['release']}"
                    )
                wlink_plan = plan.get("wlink")
                if wlink_plan is None:
                    console.info("wlink: skip")
                elif wlink_plan["selection"]["state"] == "unsupported":
                    console.warning(
                        "wlink: unsupported host; install it manually and use "
                        "--tool/ECOS_WLINK"
                    )
                else:
                    console.info(
                        "wlink: "
                        f"{wlink_plan['selection']['release']} "
                        f"({wlink_plan['selection']['host']})"
                    )
                console.info(
                    "Python dependencies: "
                    + ", ".join(plan["python_dependencies"]["packages"])
                )
                console.info(
                    "Host build dependencies: "
                    + ", ".join(plan["host_dependencies"]["packages"])
                )
                if configuration_plan["state"] == "disabled":
                    console.info("Shell configuration: disabled")
                else:
                    console.info(
                        f"Shell configuration: {configuration_plan['config_file']}"
                    )
                for item in plan_diagnostics:
                    console.warning(f"[{item['code']}] {item['message']}")
                    console.info(f"Suggestion: {item['suggestion']}")
            return 0

        host_dependency_result = install_host_dependencies(
            host_prefix,
            force=args.force,
            progress=console.message,
        )
        plan["host_dependencies"]["installation"] = host_dependency_result
        toolchain_result = None
        if not args.skip_toolchain:
            assert manifest is not None and host is not None and selection is not None
            installation = toolchain.install_toolchain(
                manifest,
                toolchain.default_prefix(),
                host,
                args.cache_dir,
                archive_override=args.archive,
                force=args.force or args.force_toolchain,
                progress=console.message,
                download_progress=console.download,
            )
            toolchain_result = {
                "selection": selection,
                "installation": installation,
            }
        wlink_result = None
        if not args.skip_wlink:
            wlink_result = managed_tools.install_wlink(
                host_prefix,
                args.cache_dir,
                archive_override=args.wlink_archive,
                force=args.force,
                progress=console.message,
                download_progress=console.download,
            )

        if mode == "release":
            deployed = install_sdk_core(
                source_root, prefix, progress=console.message, host_prefix=host_prefix,
            )
            plan["sdk_installation"] = deployed["sdk_installation"]
        else:
            plan["sdk_installation"] = {"state": "checkout"}
        with sdk_registration_transaction(registry, plan):
            with _publish_cli(
                source_root, host_prefix, cli_plan,
                no_activate=args.no_activate, allow_cli_downgrade=args.allow_cli_downgrade,
                install_python=True, force=args.force, progress=console.message,
            ) as python_result, _configure_profile(
                host_prefix, shell, args.shell_profile, configuration_plan
            ) as config:
                plan["python_dependencies"]["installation"] = python_result
                # Registration is the final atomic write. A failed registration leaves
                # the active SDK unchanged and unwinds the shell and CLI publication.
                registration = registry.register(
                    prefix,
                    name=args.registration_name,
                    kind="release" if mode == "release" else "checkout",
                    activate=not args.no_activate,
                    replace=args.force or args.replace_registration,
                    expected_state=expected_state,
                )
        data = {
            **plan,
            "toolchain": toolchain_result,
            "wlink": wlink_result,
            "registration": registration,
            "environment": {**plan["environment"], "configuration": config},
        }
        if args.output_format == "json":
            print(json.dumps(result_envelope("ok", data), indent=2, ensure_ascii=False))
        else:
            _print_text(data, console)
        return 0
    except PythonDependencyError as exc:
        return _emit_error(
            args.output_format,
            "ECOS_PYTHON_DEPENDENCY_INSTALL_FAILED",
            str(exc),
            6,
        )
    except HostDependencyError as exc:
        return _emit_error(
            args.output_format,
            "ECOS_HOST_DEPENDENCY_INSTALL_FAILED",
            str(exc),
            6,
        )
    except managed_tools.ManagedToolError as exc:
        return _emit_error(
            args.output_format,
            "ECOS_WLINK_INSTALL_FAILED",
            str(exc),
            5,
            suggestion=(
                "Rerun with --skip-wlink to install the SDK without wlink, "
                "or pass --wlink-archive for an offline archive."
            ),
        )
    except InstallerError as exc:
        return _emit_error(args.output_format, "ECOS_INSTALL_CONFIG_INVALID", str(exc), 3)
    except SdkRegistrationConflict as exc:
        return _emit_error(
            args.output_format,
            "ECOS_SDK_REGISTRATION_CONFLICT",
            str(exc),
            3,
            suggestion=(
                "Use --replace-registration to replace only the conflicting "
                "registration, or --force to reinstall SDK files and replace it. "
                "Use --registration-name NAME to register it under another name."
            ),
        )
    except SdkRegistryError as exc:
        return _emit_error(args.output_format, "ECOS_SDK_REGISTRY_INVALID", str(exc), 3)
    except sdk_manifest.SdkManifestError as exc:
        return _emit_error(args.output_format, "ECOS_SDK_MANIFEST_INVALID", str(exc), 3)
    except toolchain.DownloadError as exc:
        return _emit_error(args.output_format, "ECOS_TOOLCHAIN_DOWNLOAD_FAILED", str(exc), 6)
    except toolchain.ToolchainError as exc:
        return _emit_error(args.output_format, "ECOS_TOOLCHAIN_INSTALL_FAILED", str(exc), 5)
    except OSError as exc:
        return _emit_error(args.output_format, "ECOS_INSTALL_IO_FAILED", str(exc), 5)
