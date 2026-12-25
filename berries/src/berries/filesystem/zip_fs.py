"""A read-only path view of an open ZIP archive."""

import glob
import operator as op
import os
import re
from bisect import bisect_left
from collections import defaultdict
from dataclasses import dataclass, field
from errno import EISDIR, ENOENT, ENOTDIR
from functools import cached_property
from io import BufferedReader, TextIOWrapper
from pathlib import PurePath, PurePosixPath
from string import ascii_letters
from typing import cast, overload
from warnings import warn
from zipfile import BadZipFile, ZipExtFile, ZipFile
lazy from collections.abc import Iterable, Iterator, Mapping
lazy from types import TracebackType
lazy from typing import IO, Literal, Self
lazy from zipfile import ZipInfo

from collex.proxy import MappingProxy

lazy from berries.types import StrPath

from .composite_path import CompositePath


def _relative(path: StrPath) -> PurePosixPath:
    relative = PurePosixPath(path)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError(f'Expected a relative ZIP path: {path!r}')
    return relative


class ZipFileSystem:
    """Open a ZIP from a path or borrow an existing ``ZipFile``.

    The filesystem closes archives it opens. The caller owns a supplied
    ``ZipFile``.

    Paths use raw POSIX member names. For identical names, ``keep_last``
    selects the last occurrence in central directory order when true and
    the first when false. With ``normalize_seps``, backslashes in member
    names become slashes. When spellings collide, the last spelling wins and
    ``keep_last`` selects the occurrence of that spelling. A trailing slash marks
    a directory. ``reject_drive_prefix`` excludes names starting with a drive letter
    and colon. A supplied ``members`` mapping may assign aliases to specific entries.
    """

    def __init__(
        self,
        archive: StrPath | ZipFile,
        /,
        *,
        keep_last: bool = True,
        normalize_seps: bool = False,
        reject_drive_prefix: bool = False,
        members: Mapping[str, ZipInfo] | None = None,
    ) -> None:
        self._keep_last = keep_last
        self._normalize_seps = normalize_seps
        self._reject_drive_prefix = reject_drive_prefix
        self._explicit_members = members is not None
        if members is not None:
            self._index = self._build_index(members.items())
        self._first_lookup: tuple[str, ZipInfo] | None = None
        if isinstance(archive, ZipFile):
            self.archive = archive
            self._owns_archive = False
        else:
            self.archive = ZipFile(archive)
            self._owns_archive = True

    def __repr__(self) -> str:
        source = self.archive.filename if self._owns_archive else self.archive
        args = [repr(source)]
        if not self._keep_last:
            args.append('keep_last=False')
        if self._normalize_seps:
            args.append('normalize_seps=True')
        if self._reject_drive_prefix:
            args.append('reject_drive_prefix=True')
        if self._explicit_members:
            args.append(f'members={dict(self.members)!r}')
        return f'{type(self).__name__}({", ".join(args)})'

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Close an archive opened by this filesystem."""
        if self._owns_archive:
            self.archive.close()

    @property
    def root(self) -> ZipPath:
        return ZipPath(self)

    @property
    def members(self) -> MappingProxy[str, ZipInfo]:
        """Selected entries in first appearance order of their visible names."""
        return self._index.members

    @property
    def invalid_paths(self) -> tuple[str, ...]:
        """Original spellings rejected by this view, in input order."""
        return self._index.invalid_paths

    def _is_member_name(self, name: str) -> bool:
        if (
            self._reject_drive_prefix
            and len(name) >= 2
            and name[1] == ':'
            and name[0] in ascii_letters
        ):
            return False
        return '\0' not in name and all(
            part not in {'', '.', '..'} for part in name.removesuffix('/').split('/')
        )

    @cached_property
    def _index(self) -> _MemberIndex:
        return self._build_index((info.orig_filename, info) for info in self.archive.infolist())

    def _build_index(self, entries: Iterable[tuple[str, ZipInfo]]) -> _MemberIndex:
        selected: dict[str, ZipInfo] = {}
        first: dict[str, ZipInfo] = {}
        invalid: list[str] = []
        for raw, info in entries:
            name = raw.replace('\\', '/') if self._normalize_seps else raw
            if name in ('', '/'):
                continue
            if not self._is_member_name(name):
                invalid.append(raw)
                continue
            if self._keep_last or self._explicit_members:
                selected[name] = info
            elif self._normalize_seps:
                selected[name] = first.setdefault(raw, info)
            else:
                selected.setdefault(name, info)
        return _MemberIndex(selected, tuple(invalid))

    def _scan_member(self, name: str) -> ZipInfo | None:
        entries = self.archive.infolist()
        if not self._normalize_seps:
            ordered = reversed(entries) if self._keep_last else iter(entries)
            for info in ordered:
                if info.orig_filename == name:
                    return info
            return None
        # Keep only spellings of the requested name, in registration order.
        first: dict[str, ZipInfo] = {}
        selected = None
        for info in entries:
            raw = info.orig_filename
            if raw == name or ('\\' in raw and raw.replace('\\', '/') == name):
                selected = info if self._keep_last else first.setdefault(raw, info)
        return selected

    def _find_member(self, name: str) -> ZipInfo | None:
        if '_index' in self.__dict__:
            return self._index.members.get(name)

        # Give the first file a single scan. A different lookup builds the shared index.
        if self._first_lookup is not None:
            first_name, info = self._first_lookup
            if name == first_name:
                return info
        elif (
            (not self._normalize_seps or '\\' not in name)
            and self._is_member_name(name)
            and (info := self._scan_member(name)) is not None
        ):
            self._first_lookup = (name, info)
            return info
        return self._index.members.get(name)


@dataclass(slots=True)
class _Directory:
    """Direct children built only for a subtree requested by walk()."""

    complete: bool = False
    dirs: defaultdict[str, _Directory] = field(default_factory=lambda: defaultdict(_Directory))
    files: list[str] = field(default_factory=list)


class _MemberIndex:
    def __init__(self, members: Mapping[str, ZipInfo], invalid_paths: tuple[str, ...]) -> None:
        self.members = MappingProxy(members)
        self.invalid_paths = invalid_paths
        self._walk_root = _Directory()

    @cached_property
    def names(self) -> list[str]:
        return sorted(self.members)

    def is_dir(self, name: str) -> bool:
        if not name:
            return True
        prefix = f'{name}/'
        start = bisect_left(self.names, prefix)
        return start < len(self.names) and self.names[start].startswith(prefix)

    def below(self, name: str) -> Iterator[str]:
        prefix = f'{name}/' if name else ''
        names = self.names
        start = bisect_left(names, prefix)
        for i in range(start, len(names)):
            member = names[i]
            if not member.startswith(prefix):
                break
            yield member

    def subtree(self, path: PurePosixPath) -> _Directory:
        """Reuse an indexed ancestor or populate only the requested prefix."""
        target = self._walk_root
        complete = target.complete
        for name in path.parts:
            target = target.dirs[name]
            complete = complete or target.complete
        if complete:
            return target
        key = path.as_posix() if path.parts else ''
        start = len(key) + 1 if key else 0
        tree = _Directory()
        for member in self.below(key):
            *dirs, filename = member[start:].split('/')
            node = tree
            for dirname in dirs:
                node = node.dirs[dirname]
            if filename:
                node.files.append(filename)
        target.dirs = tree.dirs
        target.files = tree.files
        target.complete = True
        return target


class ZipPath:
    """A path inside a ZIP filesystem, with no ownership of its file handle."""

    __slots__ = ('_at', '_fs')

    def __init__(self, fs: ZipFileSystem, at: StrPath = '') -> None:
        self._fs = fs
        self._at = _relative(at)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ZipPath):
            return NotImplemented
        return self._fs is other._fs and self._at == other._at

    def __hash__(self) -> int:
        return hash((id(self._fs), self._at))

    def __str__(self) -> str:
        return self._at.as_posix()

    def __repr__(self) -> str:
        name = type(self).__name__
        if not self._at.parts:
            return f'{name}({self._fs!r})'
        return f'{name}({self._fs!r}, {self._at.as_posix()!r})'

    @property
    def fs(self) -> ZipFileSystem:
        return self._fs

    @property
    def at(self) -> PurePosixPath:
        return self._at

    @property
    def name(self) -> str:
        return self._at.name

    def _archive_path(self) -> PurePath:
        filename = self._fs.archive.filename
        if filename is None:
            raise ValueError('The ZIP archive has no physical path')
        return PurePath(filename)

    def as_composite(self) -> CompositePath:
        """Capture the archive spelling and member path without retaining this view."""
        return CompositePath(self._archive_path(), self._at)

    @overload
    def relative_to(self, other: ZipPath) -> PurePosixPath: ...

    @overload
    def relative_to(self, other: PurePath) -> CompositePath: ...

    def relative_to(self, other: ZipPath | PurePath) -> PurePosixPath | CompositePath:
        """Use a directory in this ZIP view or a lexical ancestor of the archive."""
        if isinstance(other, ZipPath):
            fs, base = other._fs, other._at  # noqa: SLF001
            if self._fs is not fs:
                raise ValueError('ZIP paths belong to different filesystems')
            if not base.parts:
                return self._at
            return self._at.relative_to(base)
        if not isinstance(other, PurePath):
            raise TypeError('Expected a ZIP path or a host path')
        return CompositePath(self._archive_path().relative_to(other), self._at)

    def is_relative_to(self, other: ZipPath | PurePath) -> bool:
        try:
            self.relative_to(other)
        except ValueError:
            return False
        return True

    def joinpath(self, *parts: StrPath) -> ZipPath:
        return ZipPath(self._fs, self._at.joinpath(*parts))

    def __truediv__(self, part: StrPath) -> ZipPath:
        return self.joinpath(part)

    def _key(self) -> str:
        return self._at.as_posix() if self._at.parts else ''

    def exists(self) -> bool:
        return self.is_file() or self.is_dir()

    def is_file(self) -> bool:
        return bool(self._at.parts) and self._fs._find_member(self._key()) is not None  # noqa: SLF001

    def is_dir(self) -> bool:
        return not self._at.parts or self._fs._index.is_dir(self._key())  # noqa: SLF001

    def iterdir(self) -> Iterator[ZipPath]:
        if not self.is_dir():
            raise NotADirectoryError(ENOTDIR, 'ZIP path is not a directory', str(self._at))
        key = self._key()
        start = len(key) + 1 if key else 0
        children: set[str] = set()
        for member in self._fs._index.below(key):  # noqa: SLF001
            if name := member[start:].partition('/')[0]:
                children.add(name)
        for name in sorted(children):
            yield self / name

    def walk(self) -> Iterator[tuple[ZipPath, list[str], list[str]]]:
        """Walk top-down. Pruning or reordering dirnames affects only this traversal."""
        if not self.is_dir():
            return
        tree = self._fs._index.subtree(self._at)  # noqa: SLF001
        stack: list[tuple[ZipPath, _Directory]] = [(self, tree)]
        while stack:
            directory, node = stack.pop()
            dirs = sorted(node.dirs)
            yield directory, dirs, node.files.copy()
            for name in reversed(dirs):
                if name in node.dirs:
                    stack.append((directory / name, node.dirs[name]))

    def glob(self, pattern: StrPath, *, case_sensitive: bool | None = None) -> Iterator[ZipPath]:
        """Yield matching paths, including inferred directories.

        A trailing slash selects directories. ZIP matching is case-sensitive
        by default. An insensitive match preserves each original spelling.
        """
        raw_pattern = pattern.as_posix() if isinstance(pattern, PurePath) else os.fspath(pattern)
        relative = _relative(raw_pattern)
        if not relative.parts:
            raise ValueError(f'Expected a nonempty ZIP glob pattern: {pattern!r}')
        dirs_only = raw_pattern.endswith('/')
        if case_sensitive is not False and not any(char in str(relative) for char in '*?['):
            path = self / relative
            matched = path.is_dir() if dirs_only else path.exists()
            if matched:
                yield path
            return
        match = re.compile(
            glob.translate(relative.as_posix(), recursive=True, include_hidden=True, seps='/'),
            re.IGNORECASE if case_sensitive is False else 0,
        ).fullmatch

        base = self._key()
        prefix = base
        if case_sensitive is not False:
            for part in relative.parts[:-1]:
                if any(char in part for char in '*?['):
                    break
                prefix = f'{prefix}/{part}' if prefix else part

        start = len(base) + 1 if base else 0
        index = self._fs._index  # noqa: SLF001
        seen_dirs: set[str] = set()
        yielded: set[str] = set()
        if match('') and index.is_dir(base):
            yield self
        for member in index.below(prefix):
            name = member.removesuffix('/')
            if member == name and not dirs_only and name not in yielded and match(name[start:]):
                yielded.add(name)
                yield ZipPath(self._fs, name)
            dir_name = name if member != name else name.rpartition('/')[0]
            while dir_name and dir_name != base and dir_name not in seen_dirs:
                seen_dirs.add(dir_name)
                candidate = dir_name[start:]
                if (match(candidate) or match(f'{candidate}/')) and dir_name not in yielded:
                    yielded.add(dir_name)
                    yield ZipPath(self._fs, dir_name)
                dir_name = dir_name.rpartition('/')[0]

    @property
    def zip_info(self) -> ZipInfo:
        """Return the backing member for this file."""
        name = self._key()
        info = self._fs._find_member(name)  # noqa: SLF001
        if info is not None:
            return info
        if self._fs._index.is_dir(name):  # noqa: SLF001
            raise IsADirectoryError(EISDIR, 'ZIP path is a directory', str(self._at))
        raise FileNotFoundError(ENOENT, 'ZIP member not found', str(self._at))

    @overload
    def open(
        self,
        mode: Literal['r', 'rt', 'tr'] = 'r',
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> IO[str]: ...

    @overload
    def open(
        self,
        mode: Literal['rb', 'br'],
        buffering: int = -1,
        encoding: None = None,
        errors: None = None,
        newline: None = None,
    ) -> IO[bytes]: ...

    def open(
        self,
        mode: Literal['r', 'rt', 'tr', 'rb', 'br'] = 'r',
        buffering: int = -1,
        encoding: str | None = None,
        errors: str | None = None,
        newline: str | None = None,
    ) -> IO[str] | IO[bytes]:
        if mode not in ('r', 'rt', 'tr', 'rb', 'br'):
            raise ValueError(f'Unsupported mode for ZIP reading: {mode!r}')
        binary = 'b' in mode
        buffering = op.index(buffering)
        if binary:
            if encoding is not None or errors is not None or newline is not None:
                raise ValueError('Binary mode does not accept encoding, errors or newline')
            if buffering == 1:
                warn(
                    "line buffering (buffering=1) isn't supported in binary mode, "
                    'the default buffer size will be used',
                    RuntimeWarning,
                    stacklevel=2,
                )
        elif buffering == 0:
            raise ValueError("can't have unbuffered text I/O")
        info = self.zip_info
        try:
            stream = self._fs.archive.open(info)
        except RuntimeError as error:
            # zipfile reports encryption and unsupported compression at open.
            raise BadZipFile(f'Cannot open ZIP entry {info.filename!r}: {error}') from error
        try:
            if buffering > 1:
                stream = BufferedReader(cast(ZipExtFile, stream), buffering)
            if binary:
                return stream
            return TextIOWrapper(stream, encoding, errors, newline, line_buffering=buffering == 1)
        except BaseException:
            stream.close()
            raise

    def read_bytes(self) -> bytes:
        with self.open('rb') as file:
            return file.read()

    def read_text(
        self, encoding: str | None = None, errors: str | None = None, newline: str | None = None
    ) -> str:
        with self.open(encoding=encoding, errors=errors, newline=newline) as file:
            return file.read()
