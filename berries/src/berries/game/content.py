"""Game and Mod content roots, ZIP member selection and resource discovery."""

import os
import stat
from collections.abc import Callable, Collection, Generator, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePath, PurePosixPath
from string import ascii_letters
from typing import Self
from zipfile import BadZipFile, ZipFile, ZipInfo

from pydantic_core import core_schema

import berries.filesystem as fs
from berries.types import StrPath

from . import dialog
from .dialog.loader import iter_directory_files

__all__ = [
    'CONTENT_DIRNAME',
    'DIALOG_DIR',
    'MAPS_DIR',
    'BadContentEntry',
    'BadZipContentEntry',
    'ContentPath',
    'ContentZipFile',
    'ZipMemberIndex',
    'find_exact_child',
    'iter_dialog_files',
    'iter_map_files',
    'open_root',
    'open_zip_root',
    'validate_campaign_dir_path',
    'validate_map_file_path',
]

CONTENT_DIRNAME = 'Content'


def normalize_virtual_segment(segment: StrPath) -> str:
    """Validate one raw path argument before pathlib can collapse its segments."""
    normalized = (
        ''
        if isinstance(segment, PurePath) and not segment.parts
        else os.fspath(segment).replace('\\', '/')
    )
    if not normalized:
        return normalized
    has_windows_drive = (
        len(normalized) >= 2 and normalized[0] in ascii_letters and normalized[1] == ':'
    )
    if has_windows_drive or normalized.startswith('/') or normalized.endswith('/'):
        raise ValueError('Content paths must be relative and must not end with a separator.')
    if any(part in {'', '.', '..'} for part in normalized.split('/')):
        raise ValueError('Content paths must not contain empty, dot, or parent segments.')
    return normalized


class ContentPath(PurePosixPath):
    """An exact, relative path in Everest's virtual content tree.

    This is a supported subset of Everest paths, not its resource lookup model.
    Backslashes become slashes; empty, dot, parent, absolute, and drive-prefixed
    segments are rejected before pathlib can normalize them. In particular,
    repeated separators are unsupported rather than aliases of another path.
    Everest may register such names and later redirect reads or fall back to
    physical files; this type deliberately does not emulate those edge cases.

    Ordinary ZIPs created from a directory tree with relative member names,
    single separators, and no dot/parent segments have no such discrepancy.
    ZIP reads retain original member names and ZipInfo independently of this
    value, including duplicate names and file/directory coexistence. Hidden
    entries remain representable here; resource loaders decide to ignore them.
    Pass raw strings at external boundaries: a preconstructed PurePath may
    already have discarded unsupported segments and cannot recover them.
    """

    def __init__(self, *segments: StrPath) -> None:
        super().__init__(*map(normalize_virtual_segment, segments))

    def with_segments(self, *segments: StrPath) -> Self:
        """Construct a derived path without exposing pathlib's ``'.'`` root spelling."""
        return type(self)(
            *(
                '' if isinstance(segment, ContentPath) and not segment.parts else segment
                for segment in segments
            )
        )

    @classmethod
    def __get_pydantic_core_schema__(
        cls, _source_type: object, _handler: object
    ) -> core_schema.CoreSchema:
        from_string = core_schema.no_info_after_validator_function(cls, core_schema.str_schema())
        return core_schema.json_or_python_schema(
            json_schema=from_string,
            python_schema=core_schema.union_schema(
                [core_schema.is_instance_schema(cls), from_string]
            ),
            serialization=core_schema.to_string_ser_schema(),
        )


MAPS_DIR = ContentPath('Maps')
DIALOG_DIR = ContentPath('Dialog')


def validate_map_file_path(path: ContentPath) -> None:
    """Require a virtual map file under ``Maps/`` with a lowercase ``.bin`` suffix."""
    parts = path.parts
    if len(parts) < 2 or parts[0] != MAPS_DIR.name or path.suffix != '.bin':
        raise ValueError(f'Not a map file path: {path!r}')


def validate_campaign_dir_path(path: ContentPath) -> None:
    """Require ``Maps`` itself or a directory beneath it in the virtual content tree."""
    parts = path.parts
    if not parts or parts[0] != MAPS_DIR.name:
        raise ValueError(f'Not a campaign directory: {path!r}')


class BadContentEntry(Exception):
    pass


class BadZipContentEntry(BadContentEntry, BadZipFile):
    pass


@dataclass(frozen=True)
class ZipMemberIndex:
    """Everest member selection and the raw paths omitted from the content tree."""

    invalid_paths: tuple[str, ...]
    entries: Mapping[str, ZipInfo]


class ContentZipFile(ZipFile):
    """A content archive with Everest member-name selection.

    Inherited getinfo() uses the standard library's own name lookup.
    """

    def __init__(self, root: StrPath) -> None:
        try:
            super().__init__(root)
        except (BadZipFile, UnicodeDecodeError, NotImplementedError) as error:
            raise BadZipContentEntry(f'Cannot open ZIP archive {root!r}: {error}') from error
        self.root = Path(root)

    @cached_property
    def member_index(self) -> ZipMemberIndex:
        """Validate and index ZIP members without building directory relationships."""
        invalid_paths: list[str] = []
        first_entries: dict[str, ZipInfo] = {}
        selected_names: dict[str, str] = {}
        for info in self.infolist():
            raw = info.orig_filename
            directory = raw.endswith(('/', '\\'))
            try:
                path = normalize_virtual_segment(raw[:-1] if directory else raw)
            except ValueError:
                invalid_paths.append(raw)
                continue
            if '\0' in path:
                invalid_paths.append(raw)
            elif path:
                first_entries.setdefault(raw, info)
                selected_names[path + '/' if directory else path] = raw
        return ZipMemberIndex(
            invalid_paths=tuple(invalid_paths),
            entries={key: first_entries[raw] for key, raw in selected_names.items()},
        )


class _ContentZipFileSystem(fs.ZipFileSystem):
    def __init__(self, archive: ContentZipFile) -> None:
        super().__init__(archive)
        self._content_archive = archive

    def _load_members(self) -> Mapping[str, ZipInfo]:
        return self._content_archive.member_index.entries

    def _scan_member(self, name: str) -> ZipInfo | None:
        archive = self._content_archive
        if 'member_index' in archive.__dict__:
            return archive.member_index.entries.get(name)

        # A valid virtual file name can only match original names that differ in separators.
        try:
            if normalize_virtual_segment(name) != name:
                return None
        except ValueError:
            return None

        first_entries: dict[str, ZipInfo] = {}
        selected = None
        for info in archive.infolist():
            raw = info.orig_filename
            if raw == name or ('\\' in raw and raw.replace('\\', '/') == name):
                selected = first_entries.setdefault(raw, info)
        return selected


def find_exact_child(root: fs.FileSystemPath, name: str) -> fs.FileSystemPath | None:
    """Find a direct child by stored spelling, propagating directory access errors."""
    if not name or '/' in normalize_virtual_segment(name):
        raise ValueError(f'Expected a single content name: {name!r}')
    return fs.find_exact_child(root, name)


@contextmanager
def open_zip_root(path: StrPath | ContentZipFile) -> Generator[fs.ZipPath]:
    """Yield an Everest ZIP root. Borrow a supplied archive."""
    with nullcontext(path) if isinstance(path, ContentZipFile) else ContentZipFile(path) as archive:
        yield _ContentZipFileSystem(archive).root


@contextmanager
def open_root(path: StrPath) -> Generator[fs.FileSystemPath]:
    """Yield a native directory or an Everest ZIP root for the duration of the context."""
    source = Path(path)
    mode = source.stat().st_mode
    if stat.S_ISDIR(mode):
        yield source
    elif stat.S_ISREG(mode) and source.suffix == '.zip':
        with open_zip_root(source) as root:
            yield root
    else:
        raise BadContentEntry('Invalid content root, expected a directory or ZIP file.')


def _raise_error(error: OSError) -> None:
    raise error


def iter_map_files(
    root: fs.FileSystemPath, *, on_error: Callable[[OSError], None] = _raise_error
) -> Iterator[ContentPath]:
    """Walk visible Maps files. A returning error callback skips inaccessible subtrees."""
    try:
        maps = find_exact_child(root, MAPS_DIR.name)
    except OSError as error:
        on_error(error)
        return
    if maps is None:
        return
    if isinstance(maps, Path):
        if maps.is_file():
            return
        assert isinstance(root, Path)
        yield from _walk_maps(root, maps.walk(on_error=on_error))
    else:
        assert isinstance(root, fs.ZipPath)
        yield from _walk_maps(root, maps.walk())


def _walk_maps[P: (Path, fs.ZipPath)](
    root: P, directories: Iterator[tuple[P, list[str], list[str]]]
) -> Iterator[ContentPath]:
    for directory, dirs, files in directories:
        dirs[:] = [name for name in dirs if not name.startswith('.')]
        relative = directory.relative_to(root)
        for name in files:
            if not name.startswith('.') and name.endswith('.bin'):
                yield ContentPath(relative / name)


def iter_dialog_files(
    root: fs.FileSystemPath,
    *,
    languages: Collection[str] | None = None,
    on_error: Callable[[dialog.DialogReadError], None] | None = None,
) -> Iterator[fs.ReadableFile]:
    """Yield direct candidates while the caller owns the content root."""
    try:
        if isinstance(root, fs.ZipPath) and isinstance(root.fs.archive, ContentZipFile):
            # The virtual index retains first registration order even when the
            # selected bytes change. ZipPath.iterdir() sorts names instead.
            prefix = (root.at / DIALOG_DIR).as_posix() + '/'
            for name in root.fs.archive.member_index.entries:
                if not name.startswith(prefix):
                    continue
                child = name[len(prefix) :]
                if '/' in child:
                    continue
                lang = dialog.lang_from_filename(child)
                if lang is not None and (languages is None or lang in languages):
                    yield root / DIALOG_DIR / child
            return
        directory = find_exact_child(root, DIALOG_DIR.name)
        if directory is None or not directory.is_dir():
            return
    except fs.read_errors(root) as cause:
        error = dialog.DialogReadError(fs.location(root / DIALOG_DIR), cause)
        if on_error is None:
            raise error from cause
        on_error(error)
        return
    yield from iter_directory_files(directory, languages=languages, on_error=on_error)
