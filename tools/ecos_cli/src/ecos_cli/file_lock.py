"""Crash-released locks used by SDK transactions. Standard library only."""

from __future__ import annotations

import errno
import os
import stat
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional


class LockBusy(RuntimeError):
    """The owner is still holding the OS lock."""


class InvalidLock(RuntimeError):
    """The lock file is not a private regular file."""


def _regular(path: Path) -> os.stat_result:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise InvalidLock(f"unsafe lock path: {path}")
    return info


def _try_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _same_file(path: Path, owned: os.stat_result) -> bool:
    try:
        return os.path.samestat(owned, _regular(path))
    except FileNotFoundError:
        return False


def _acquire(path: Path, transient: bool) -> Optional[tuple[int, os.stat_result]]:
    try:
        _regular(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    acquired = False
    try:
        try:
            _try_lock(fd)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            return None
        # The previous owner may have unlinked the open file before we
        # acquired it. Close and retry the path instead of using an old inode.
        owned = os.fstat(fd)
        if not _same_file(path, owned):
            return None
        if transient and owned.st_size:
            # Older CLI versions store a PID and don't take OS locks. Never
            # delete their lock based on elapsed time, or truncate an unknown file.
            return None
        acquired = True
        return fd, owned
    finally:
        if not acquired:
            os.close(fd)


@contextmanager
def exclusive_lock(path: Path, *, timeout: float = 0, transient: bool = False) -> Iterator[None]:
    """The OS releases ownership even when a process exits without cleanup."""
    deadline = time.monotonic() + timeout
    while True:
        handle = _acquire(path, transient)
        if handle is not None:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LockBusy(str(path))
        time.sleep(min(remaining, 0.05))

    fd, owned = handle
    try:
        yield
    finally:
        try:
            if transient and os.name != "nt" and _same_file(path, owned):
                path.unlink()
        finally:
            os.close(fd)
        if transient and os.name == "nt":
            # Windows disallows deleting a lock with an active open handle.
            # A new owner may already have opened it and will do the cleanup.
            try:
                if _same_file(path, owned):
                    path.unlink()
            except (FileNotFoundError, PermissionError):
                pass
