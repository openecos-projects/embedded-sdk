"""Plan and publish the managed host CLI using only the standard library."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Mapping, Optional, Sequence

from .dependencies import PYTHON_DEPENDENCY_RELATIVE_ROOT
from .file_lock import InvalidLock, LockBusy, exclusive_lock


class InstallerError(RuntimeError):
    """An SDK installation cannot be completed safely."""


PACKAGE = Path("lib/ecos/cli/ecos_cli")
LAUNCH_DESCRIPTOR = Path("share/ecos/cli-launch.json")
ROLLBACK = Path(".ecos-cli-rollback")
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
        directory = relative in (PACKAGE, PYTHON_DEPENDENCY_RELATIVE_ROOT, ROLLBACK)
        if path.exists() and not (path.is_dir() if directory else path.is_file()):
            raise InstallerError(f"unexpected host CLI path: {path}")


def installed_identity(
    host: Path, previous: Optional[Mapping[Path, Optional[Path]]] = None,
) -> Optional[tuple[str, str]]:
    validate_paths(host, (PACKAGE, LAUNCH_DESCRIPTOR, Path("bin/ecos")))
    original = previous or {}
    package = original.get(PACKAGE, host / PACKAGE)
    if package is None or not package.exists():
        return None
    launcher = original.get(Path("bin/ecos"), host / "bin/ecos")
    descriptor = original.get(LAUNCH_DESCRIPTOR, host / LAUNCH_DESCRIPTOR)
    if not launcher or not launcher.is_file() or not descriptor or not descriptor.is_file():
        raise InstallerError(f"missing ECOS host launcher or descriptor at {host}")
    try:
        launch = json.loads(descriptor.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise InstallerError(f"invalid ECOS launcher descriptor at {host}") from exc
    if (
        not isinstance(launch, dict)
        or launch.get("schema_version") != 1
        or launch.get("script") != str(host / "bin/ecos")
    ):
        raise InstallerError(f"ECOS launcher descriptor does not identify {host / 'bin/ecos'}")
    return identity(package)


_PENDING = ".ecos-cli-recovery"
_LOCK = ".ecos-cli-install.lock"


def _check_node(path: Path, *, directory: bool) -> None:
    info = path.lstat()
    regular = stat.S_ISDIR(info.st_mode) if directory else (
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if not regular or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise InstallerError(f"unsafe CLI installation path: {path}")


@contextmanager
def installation_lock(host: Path) -> Iterator[None]:
    """Use one persistent inode. The OS drops its lock even on forced termination."""
    path = host / _LOCK
    try:
        with exclusive_lock(path):
            yield
    except LockBusy as exc:
        raise InstallerError(f"host CLI installation already in progress: {path}") from exc
    except InvalidLock as exc:
        raise InstallerError(str(exc)) from exc


def _fingerprint(path: Path, *, portable: bool = False) -> Optional[str]:
    """Track renames by inode for recovery, or compare copies for explicit rollback."""
    if not os.path.lexists(path):
        return None
    digest = hashlib.sha256()

    def visit(item: Path) -> None:
        info = item.lstat()
        directory = stat.S_ISDIR(info.st_mode)
        _check_node(item, directory=directory)
        # On Windows the inferred execute bit changes when ecos.cmd is renamed.
        mode = stat.S_IFMT(info.st_mode) if os.name == "nt" else info.st_mode
        key = (
            item.relative_to(path).as_posix(), None if portable else info.st_ino,
            mode, None if portable and directory else info.st_size,
        )
        digest.update(json.dumps(key).encode("ascii"))
        if directory:
            for child in sorted(item.iterdir()):
                visit(child)
        else:
            with item.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 128), b""):
                    digest.update(block)

    visit(path)
    return digest.hexdigest()


def _journal(
    host: Path, files: Sequence[Path], staged: Path, remove: Sequence[Path],
) -> None:
    # Store backups under numeric slots. Never take a destination from the journal.
    temporary = staged / _PENDING
    temporary.mkdir()
    entries = {}
    for relative in files:
        target = host / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        incoming = _fingerprint(staged / relative)
        if (incoming is None) != (relative in remove):
            raise InstallerError(f"unexpected staged CLI path: {relative}")
        entries[relative.as_posix()] = [_fingerprint(target), incoming]
    _write_record(temporary, host, entries)
    temporary.replace(host / _PENDING)


def _write_record(
    temporary: Path, host: Path, entries: dict[str, list[Optional[str]]], *, snapshot: bool = False,
) -> None:
    schema = "snapshot-1" if snapshot else 1
    record = json.dumps([schema, str(host), entries], sort_keys=True).encode("ascii")
    with (temporary / "journal").open("xb") as stream:
        stream.write(hashlib.sha256(record).hexdigest().encode("ascii") + b"\n" + record)
        stream.flush()
        os.fsync(stream.fileno())


def _read_record(
    pending: Path, host: Path, files: Sequence[Path], *, snapshot: bool = False,
) -> dict[Path, tuple[Optional[str], Optional[str]]]:
    """Only return slots from the caller's allowlist, never paths taken from disk."""
    _check_node(pending, directory=True)
    journal = pending / "journal"
    action = "rollback" if snapshot else "recovery"
    invalid = f"invalid host CLI {action} record: {journal}"
    try:
        _check_node(journal, directory=False)
        if journal.stat().st_size > 65536:
            raise InstallerError(invalid)
        digest, record = journal.read_bytes().split(b"\n", 1)
        if digest != hashlib.sha256(record).hexdigest().encode("ascii"):
            raise InstallerError(invalid)
        schema, root, entries = json.loads(record)
    except (OSError, ValueError, RecursionError, TypeError) as exc:
        raise InstallerError(invalid) from exc
    valid_schema = schema == "snapshot-1" if snapshot else (type(schema) is int and schema == 1)
    if not valid_schema or root != str(host) or not isinstance(entries, dict):
        raise InstallerError(invalid)
    if (
        PYTHON_DEPENDENCY_RELATIVE_ROOT.as_posix() in entries
        and PYTHON_DEPENDENCY_RELATIVE_ROOT not in files
    ):
        files = (*files, PYTHON_DEPENDENCY_RELATIVE_ROOT)
    if not snapshot and ROLLBACK.as_posix() in entries and ROLLBACK not in files:
        files = (*files, ROLLBACK)
    validate_paths(host, files)
    if set(entries) != {p.as_posix() for p in files}:
        raise InstallerError(invalid)
    allowed = {"journal", *(str(i) for i in range(len(files)))}
    if any(p.name not in allowed for p in pending.iterdir()):
        raise InstallerError(invalid)

    pairs = {}
    for relative in files:
        pair = entries[relative.as_posix()]
        if not isinstance(pair, list) or len(pair) != 2:
            raise InstallerError(invalid)
        before, incoming = pair
        if not all(
            isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
            for v in (before, incoming) if v is not None
        ):
            raise InstallerError(invalid)
        pairs[relative] = (before, incoming)
    # Only explicit rollback can remove a path absent before the upgrade.
    consuming = ROLLBACK in pairs and pairs[ROLLBACK][1] is None
    for relative, (before, incoming) in pairs.items():
        if incoming is None and (
            not consuming or before is None or relative in (PACKAGE, LAUNCH_DESCRIPTOR, Path("bin/ecos"))
        ):
            raise InstallerError(invalid)
    return pairs


def previous_files(host: Path, files: Sequence[Path]) -> dict[Path, Optional[Path]]:
    """Read the pre-install view for preview and validate all files before restoring any."""
    pending = host / _PENDING
    if not os.path.lexists(pending):
        return {}
    pairs = _read_record(pending, host, files)
    previous: dict[Path, Optional[Path]] = {}
    for i, (relative, (before, incoming)) in enumerate(pairs.items()):
        target = host / relative
        backup = pending / str(i)
        saved = _fingerprint(backup)
        current = _fingerprint(target)
        if saved is None and current == before:
            previous[relative] = target if before else None
        elif saved == before and current in (None, incoming):
            previous[relative] = backup if before else None
        else:
            raise InstallerError(f"CLI file or backup changed, inspect {pending} before restoring {target}")
    return previous


def _restore(host: Path, files: Sequence[Path], staged: Path) -> None:
    previous = previous_files(host, files)
    for i, (relative, original) in reversed(list(enumerate(previous.items()))):
        target = host / relative
        if original == target:
            continue
        if target.exists():
            target.replace(staged / f"discard-{i}")
        if original is not None:
            original.replace(target)
    (host / _PENDING).replace(staged / _PENDING)


def recover(host: Path, files: Sequence[Path]) -> None:
    """Called only under the installation lock. A second interruption is retryable."""
    with tempfile.TemporaryDirectory(prefix=".ecos-cli-undo-", dir=host) as tmp:
        _restore(host, files, Path(tmp))


@contextmanager
def publish(
    host: Path, staged: Path, files: Sequence[Path], *,
    retain_previous: bool = False, remove: Sequence[Path] = (),
) -> Iterator[None]:
    """The staged directory is temporary. Keep pending backups outside it until commit."""
    validate_paths(host, files)
    validate_paths(staged, files)
    if retain_previous:
        from .cli_rollback import stage_snapshot

        stage_snapshot(host, staged, files)
        files = (*files, ROLLBACK)
    _journal(host, files, staged, remove)
    pending = host / _PENDING
    try:
        for i, relative in enumerate(files):
            target = host / relative
            if target.exists():
                target.replace(pending / str(i))
            if relative not in remove:
                (staged / relative).replace(target)
        yield
        pending.replace(staged / _PENDING)
    except BaseException:
        if os.path.lexists(pending):
            _restore(host, files, staged)
        raise
