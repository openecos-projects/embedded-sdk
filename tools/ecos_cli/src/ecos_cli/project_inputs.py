"""Resolve declared paths and collect the exact inputs used for a project fingerprint."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Optional

from .build_contract import BUILD_DIRECTORY, GENERATED_DIRECTORY
from .manifests import ManifestValidationError, string_list as _string_list


HEADER_SUFFIXES = {".h", ".hh", ".hpp", ".hxx", ".inc", ".def"}


def resolved_path(
    root: Path,
    value: str,
    field: str,
    manifest_path: Path,
    *,
    resolved_boundary: Optional[Path] = None,
    must_be_file: bool = True,
) -> Path:
    declared = Path(value)
    candidate = declared if declared.is_absolute() else root / declared
    resolved = candidate.resolve()
    boundary = resolved_boundary if resolved_boundary is not None else root.resolve()
    try:
        resolved.relative_to(boundary)
    except ValueError as exc:
        raise ManifestValidationError(
            f"{field} resolves outside {boundary}: {value!r} in {manifest_path}"
        ) from exc
    if must_be_file and not resolved.is_file():
        raise ManifestValidationError(
            f"{field} does not name an existing file: {resolved}"
        )
    if not must_be_file and not resolved.is_dir():
        raise ManifestValidationError(
            f"{field} does not name an existing directory: {resolved}"
        )
    return resolved


def path_list(
    root: Path,
    values: Any,
    field: str,
    manifest_path: Path,
    *,
    resolved_boundary: Optional[Path] = None,
    directories: bool = False,
) -> list[Path]:
    declared = _string_list(values, field, manifest_path)
    return [
        resolved_path(
            root,
            item,
            field,
            manifest_path,
            resolved_boundary=resolved_boundary,
            must_be_file=not directories,
        )
        for item in declared
    ]


def _handle_include_scan_error(error: OSError) -> None:
    # Match rglob's handling of inaccessible directories without hiding I/O failures.
    if not isinstance(error, PermissionError):
        raise error


class ProjectInputs:
    def __init__(
        self, project_root: Path, sdk_root: Path, user_bsp_root: Optional[Path] = None
    ) -> None:
        self.project_root = project_root.resolve()
        self.sdk_root = sdk_root.resolve()
        self.user_bsp_root = user_bsp_root.resolve() if user_bsp_root else None
        self._items: dict[str, dict[str, Any]] = {}

    def add_cmake_dependencies(self, cmake: Path) -> None:
        """Track the SDK's included modules and custom-command scripts before configure."""
        soc = cmake.parent
        shared = soc.parent
        scripts = [shared / "cmake/components.cmake"]
        if soc.name in {"ysyx-c1", "ysyx-c2", "ysyx-l3", "ysyx-l3-1"}:
            common = shared / "legacy-common"
            scripts.extend(common / name for name in (
                "CMakeLists.txt", "generate_outputs.cmake", "legacy_mem_payload.S.in",
                "legacy_mem_loader.S", "legacy_mem_loader.c", "legacy_mem_loader.lds",
            ))
        else:
            scripts.append(soc / "cmake/generate_outputs.cmake")
        for script in scripts:
            if script.is_file():
                self.add(script)

    def add(self, path: Path) -> None:
        self.add_resolved(path.resolve())

    def add_resolved(self, resolved: Path) -> None:
        """Consume a path canonicalized during this traversal, never a cached digest."""
        try:
            relative = resolved.relative_to(self.project_root)
            identity = f"project:{relative.as_posix()}"
        except ValueError:
            try:
                relative = resolved.relative_to(self.sdk_root)
                identity = f"sdk:{relative.as_posix()}"
            except ValueError as exc:
                if self.user_bsp_root is None:
                    raise ManifestValidationError(
                        f"resolved input is outside the project and SDK: {resolved}"
                    ) from exc
                try:
                    relative = resolved.relative_to(self.user_bsp_root)
                except ValueError:
                    raise ManifestValidationError(
                        f"resolved input is outside the project, SDK, and user BSP: {resolved}"
                    ) from exc
                identity = f"user-bsp:{relative.as_posix()}"
        try:
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError as exc:
            raise ManifestValidationError(f"cannot hash project input {resolved}: {exc}") from exc
        self._items[identity] = {
            "identity": identity,
            "path": str(resolved),
            "sha256": digest,
        }

    def add_include_directory(self, path: Path, *, canonical: bool = False) -> None:
        """Track headers that can affect compilation without hashing derived state."""

        directory = path if canonical else path.resolve()
        try:
            parts = directory.relative_to(self.project_root).parts
        except ValueError:
            parts = ()
        if parts[:1] in {BUILD_DIRECTORY.parts, (".git",)} or parts[:2] == GENERATED_DIRECTORY.parts:
            return

        # Discover headers afresh, but never descend into project-generated trees.
        headers: list[Path] = []
        for root, dirs, files in os.walk(directory, onerror=_handle_include_scan_error):
            parent = Path(root)
            if parent == self.project_root:
                dirs[:] = [name for name in dirs if name not in {BUILD_DIRECTORY.name, ".git"}]
            elif parent == self.project_root / GENERATED_DIRECTORY.parent:
                dirs[:] = [name for name in dirs if name != GENERATED_DIRECTORY.name]
            headers.extend(
                parent / name for name in files if Path(name).suffix.lower() in HEADER_SUFFIXES
            )
        # Every scan gets fresh directory identities. A symlink or Windows
        # reparse point must still go through full resolution and boundary checks.
        parents = {str(directory): directory}
        for candidate in sorted(headers):
            try:
                info = candidate.lstat()
            except OSError:
                if candidate.is_file():
                    self.add(candidate)
                continue
            if (not stat.S_ISREG(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                if candidate.is_file():
                    self.add(candidate)
                continue
            key = str(candidate.parent)
            if key not in parents:
                parents[key] = candidate.parent.resolve()
            self.add_resolved(parents[key] / candidate.name)

    def values(self) -> list[dict[str, Any]]:
        return [self._items[key] for key in sorted(self._items)]

    def fingerprint(self) -> str:
        canonical = [
            {"identity": item["identity"], "sha256": item["sha256"]}
            for item in self.values()
        ]
        encoded = json.dumps(
            canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
