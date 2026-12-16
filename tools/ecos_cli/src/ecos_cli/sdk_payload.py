"""Inventory and verify SDK release contents without touching user state."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from . import sdk_manifest
from .host_cli import InstallerError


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


def verify_existing(
    prefix: Path, sdk_id: str, version: str, *,
    expected: Optional[dict[str, dict[str, str]]] = None, check_files: bool = True,
) -> None:
    """Require local files, marker and any available incoming payload to agree."""
    marker = prefix / INSTALL_MARKER
    if not prefix.is_dir() or prefix.is_symlink() or marker.is_symlink() or not marker.is_file():
        raise InstallerError(f"SDK version {prefix} has no valid installation marker")
    try:
        record = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise InstallerError(f"SDK version {prefix} has no valid installation marker") from exc
    if (not isinstance(record, dict) or record.get("sdk_id") != sdk_id
            or record.get("sdk_version") != version):
        raise InstallerError(f"SDK installation marker does not match {version}: {marker}")
    if not check_files:
        return
    files = _tree_inventory(prefix)
    if (record.get("files") != files or record.get("digest") != _inventory_digest(files)
            or (expected is not None and files != expected)):
        raise InstallerError(
            f"SDK version {prefix} has different content; "
            "uninstall it explicitly before installing this version"
        )


def preview_reuse(source: Path, prefix: Path, identity: dict) -> None:
    """Apply the same release selection and excludes as staging a real install."""
    if not prefix.exists():
        return
    with tempfile.TemporaryDirectory(prefix="ecos-preview-") as directory:
        staging = Path(directory)
        _copy_sdk_files(source, staging, sdk_manifest.release_paths(identity))
        verify_existing(
            prefix, identity["sdk_id"], identity["sdk_version"],
            expected=_tree_inventory(staging),
        )
