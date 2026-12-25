"""Shared path capabilities and filesystem selection."""

import os
import zlib
from compression.zstd import ZstdError
from lzma import LZMAError
from pathlib import Path, PurePath, PurePosixPath
from typing import Protocol
from zipfile import BadZipFile
lazy from collections.abc import Iterator
lazy from typing import Self

lazy from berries.types import StrPath

from .dir_fs import DirFileSystem
from .zip_fs import ZipFileSystem, ZipPath
lazy from .composite_path import CompositePath

type FSPath = Path | ZipPath
type FileSystem = DirFileSystem | ZipFileSystem


class ReadableFile(Protocol):
    """Read one named file without assuming a storage backend."""

    @property
    def name(self) -> str: ...

    def read_bytes(self) -> bytes: ...


class ReadablePath(ReadableFile, Protocol):
    """Inspect a path and enumerate its direct children."""

    def exists(self) -> bool: ...
    def is_dir(self) -> bool: ...
    def is_file(self) -> bool: ...
    def iterdir(self) -> Iterator[Self]: ...


def read_errors(path: ReadableFile) -> tuple[type[Exception], ...]:
    """Exceptions callers may recover from while accessing this path."""
    if isinstance(path, ZipPath):
        return OSError, BadZipFile, KeyError, EOFError, zlib.error, LZMAError, ZstdError
    return (OSError,)


def find_exact_child(root: FSPath, name: str) -> FSPath | None:
    """Match the stored spelling of a single name without suppressing access errors."""
    if not name or name in {'.', '..'} or '/' in name:
        raise ValueError(f'Expected a direct child name: {name!r}')
    if isinstance(root, ZipPath):
        child = root / name
        return child if child.exists() else None
    try:
        with os.scandir(root) as entries:
            if any(entry.name == name for entry in entries):
                return root / name
    except FileNotFoundError, NotADirectoryError:
        return None
    return None


def location(path: ReadableFile) -> PurePath | CompositePath:
    """Describe a reader without retaining its filesystem or resolving its path.

    Anonymous ZIPs keep their member path. Other readers without a known
    filesystem expose only their own name.
    """
    if isinstance(path, Path):
        return PurePath(path)
    if isinstance(path, ZipPath):
        return path.at if path.fs.archive.filename is None else path.as_composite()
    return PurePosixPath(path.name)


def open_fs(path: StrPath, /) -> FileSystem:
    """Open a directory or ZIP filesystem, regardless of the archive's suffix.

    Use the returned filesystem as a context manager or close it explicitly.
    """
    source = Path(path)
    return DirFileSystem(source) if source.is_dir() else ZipFileSystem(source)
