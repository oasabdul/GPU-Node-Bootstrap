"""Injectable filesystem port.

Discovery reads procfs and sysfs through this port; installation writes config
and log files through it. Tests use an in-memory implementation.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

_MAX_READ_BYTES = 4 * 1024 * 1024


@runtime_checkable
class FileSystem(Protocol):
    """Minimal filesystem surface used by the application."""

    def read_text(self, path: str | os.PathLike[str]) -> str | None:
        """Return text content or ``None`` when unreadable/missing."""
        ...

    def exists(self, path: str | os.PathLike[str]) -> bool: ...

    def is_file(self, path: str | os.PathLike[str]) -> bool: ...

    def is_dir(self, path: str | os.PathLike[str]) -> bool: ...

    def glob(self, pattern: str) -> list[str]: ...

    def access(self, path: str | os.PathLike[str], mode: int = os.R_OK) -> bool: ...

    def listdir(self, path: str | os.PathLike[str]) -> list[str]: ...

    def write_text(
        self,
        path: str | os.PathLike[str],
        content: str,
        *,
        mode: int = 0o644,
        create_parents: bool = True,
    ) -> None:
        """Atomically replace a file's contents."""
        ...

    def append_text(
        self,
        path: str | os.PathLike[str],
        content: str,
        *,
        mode: int = 0o644,
        create_parents: bool = True,
    ) -> None:
        """Append to a file (used for append-only installation logs)."""
        ...

    def copy_file(
        self,
        source: str | os.PathLike[str],
        destination: str | os.PathLike[str],
        *,
        create_parents: bool = True,
    ) -> bool: ...

    def mkdir(self, path: str | os.PathLike[str]) -> None: ...

    def unlink(self, path: str | os.PathLike[str]) -> bool:
        """Remove a file, returning True when a file was removed."""
        ...


class RealFileSystem:
    """Filesystem adapter with errors converted into safe sentinel values."""

    def read_text(self, path: str | os.PathLike[str]) -> str | None:
        try:
            with Path(path).open("r", encoding="utf-8", errors="replace") as handle:
                return handle.read(_MAX_READ_BYTES)
        except (OSError, ValueError):
            return None

    def exists(self, path: str | os.PathLike[str]) -> bool:
        return Path(path).exists()

    def is_file(self, path: str | os.PathLike[str]) -> bool:
        return Path(path).is_file()

    def is_dir(self, path: str | os.PathLike[str]) -> bool:
        return Path(path).is_dir()

    def glob(self, pattern: str) -> list[str]:
        try:
            return sorted(str(path) for path in Path("/").glob(pattern.lstrip("/")))
        except (OSError, ValueError):
            return []

    def access(self, path: str | os.PathLike[str], mode: int = os.R_OK) -> bool:
        try:
            return os.access(path, mode)
        except (OSError, ValueError):
            return False

    def listdir(self, path: str | os.PathLike[str]) -> list[str]:
        try:
            return sorted(os.listdir(path))
        except OSError:
            return []

    def write_text(
        self,
        path: str | os.PathLike[str],
        content: str,
        *,
        mode: int = 0o644,
        create_parents: bool = True,
    ) -> None:
        target = Path(path)
        if create_parents:
            target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_name, mode)
            os.replace(tmp_name, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise

    def append_text(
        self,
        path: str | os.PathLike[str],
        content: str,
        *,
        mode: int = 0o644,
        create_parents: bool = True,
    ) -> None:
        target = Path(path)
        if create_parents:
            target.parent.mkdir(parents=True, exist_ok=True)
        new_file = not target.exists()
        with target.open("a", encoding="utf-8", newline="\n") as handle:
            if new_file:
                os.chmod(target, mode)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())

    def copy_file(
        self,
        source: str | os.PathLike[str],
        destination: str | os.PathLike[str],
        *,
        create_parents: bool = True,
    ) -> bool:
        try:
            dest = Path(destination)
            if create_parents:
                dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
            return True
        except OSError:
            return False

    def mkdir(self, path: str | os.PathLike[str]) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)

    def unlink(self, path: str | os.PathLike[str]) -> bool:
        try:
            Path(path).unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False


def backup_path_for(path: str | os.PathLike[str], timestamp: datetime | None = None) -> str:
    """Return a timestamped sibling backup path (not created)."""

    target = Path(path)
    stamp = (timestamp or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return str(target.with_name(f"{target.name}.gpu-bootstrap.{stamp}.bak"))


def unique_backup_path(fs: FileSystem, path: str | os.PathLike[str], timestamp: datetime) -> str:
    base = backup_path_for(path, timestamp)
    candidate = base
    counter = 1
    while fs.exists(candidate):
        candidate = f"{base}.{counter}"
        counter += 1
    return candidate


def backup_file(
    fs: FileSystem,
    path: str | os.PathLike[str],
    timestamp: datetime,
) -> str | None:
    """Copy an existing file to a unique timestamped backup.

    Returns ``None`` when the source does not exist. Raises ``OSError`` when the
    source exists but cannot be copied, so callers never proceed unsafely.
    """

    if not fs.exists(path):
        return None
    destination = unique_backup_path(fs, path, timestamp)
    if not fs.copy_file(path, destination):
        raise OSError(f"could not back up {path} to {destination}")
    return destination


def first_existing_parent(fs: FileSystem, path: str | os.PathLike[str]) -> str | None:
    """Find the nearest existing parent directory of a path."""

    current = Path(path)
    if current.suffix:
        current = current.parent
    for candidate in (current, *current.parents):
        if fs.is_dir(str(candidate)):
            return str(candidate)
    return None


def files_under(fs: FileSystem, directory: str) -> Iterable[str]:
    """Iterate regular file names directly under a directory."""

    for name in fs.listdir(directory):
        candidate = str(Path(directory) / name)
        if fs.is_file(candidate):
            yield candidate
