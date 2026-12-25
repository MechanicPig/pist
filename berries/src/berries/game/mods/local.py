"""Local mods and their metadata, independent of installation scanning."""

from contextlib import contextmanager
from logging import getLogger
from pathlib import Path
lazy from collections.abc import Callable, Collection, Generator, Iterator
lazy from types import TracebackType
lazy from typing import Literal, Self

import berries.filesystem as fs
from berries.game import content, dialog
from berries.game.maps import ModMap
lazy from berries.types import StrPath

from .manifest import parse_manifest
lazy from .manifest import Manifest

_LOGGER = getLogger(__name__)

COLLAB_ID_FILENAME = 'CollabUtils2CollabID.txt'
MANIFEST_FILENAME = 'everest.yaml'
MANIFEST_FALLBACK_FILENAME = 'everest.yml'
MANIFEST_FILENAMES = (MANIFEST_FILENAME, MANIFEST_FALLBACK_FILENAME)
type CollabIDIssue = Literal['empty', 'multiline']


def parse_collab_id(
    text: str, *, on_warning: Callable[[CollabIDIssue], None] | None = None
) -> str | None:
    """Trim BOM-decoded text with universal newlines, keeping all ID lines.

    Empty or multiline IDs trigger on_warning instead of the default log warning.
    """
    value = text.strip()
    if value and '\n' not in value:
        return value
    issue: CollabIDIssue = 'multiline' if value else 'empty'
    if on_warning is None:
        _LOGGER.warning('%s Collab ID', issue)
    else:
        on_warning(issue)
    return value or None


def _find_child(root: fs.FSPath, name: str) -> fs.FSPath | None:
    if not root.is_dir():
        return None
    path = root.joinpath(name)
    return path if path.is_file() else None


def find_manifest_path(root: fs.FSPath) -> fs.FSPath | None:
    """Everest uses the first matching ZIP member, but prefers .yaml in directories."""
    if isinstance(root, fs.ZipPath):
        for info in root.fs.archive.infolist():
            if info.orig_filename in MANIFEST_FILENAMES:
                return root / info.orig_filename
    else:
        for filename in MANIFEST_FILENAMES:
            if (manifest_path := _find_child(root, filename)) is not None:
                return manifest_path

    return None


def find_collab_id_path(root: fs.FSPath) -> fs.FSPath | None:
    return _find_child(root, COLLAB_ID_FILENAME)


class LocalMod:
    """Access a local directory or ZIP without scanning the installation."""

    def __init__(self, path: StrPath) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    @property
    def filename(self) -> str:
        return self.path.name

    def __repr__(self) -> str:
        return f'{type(self).__name__}({str(self.path)!r})'

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, LocalMod):
            return NotImplemented
        return self.path == other.path

    def __hash__(self) -> int:
        return hash(self.path)

    def open(self) -> ModReader:
        """Open the mod immediately. Use the reader with a context or close it explicitly."""
        return ModReader(self)

    @contextmanager
    def _open_dialog_files(self) -> Generator[Iterator[fs.ReadableFile]]:
        with self.open() as reader:
            yield content.iter_dialog_files(reader.root)

    def dialog_catalog(self) -> dialog.Catalog:
        """Create a lazy catalog that opens its own session on each cache miss."""
        return dialog.Catalog.from_opener(self._open_dialog_files)


type _ReadErrorHandler = Callable[[str, Exception], None]


class ModReader:
    """Read one open mod. Consume file iterators before closing the reader."""

    def __init__(self, source: LocalMod) -> None:
        self._source = source
        self._fs = content.open_fs(source.path)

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
        """Release the archive owned by this reader, if any."""
        self._fs.close()

    @property
    def source(self) -> LocalMod:
        return self._source

    @property
    def root(self) -> fs.FSPath:
        return self._fs.root

    @property
    def is_archive(self) -> bool:
        return isinstance(self._fs, fs.ZipFileSystem)

    @staticmethod
    def _read_text(path: fs.FSPath, on_error: _ReadErrorHandler | None) -> str | None:
        try:
            return path.read_text(encoding='utf-8-sig')
        except (UnicodeDecodeError,) + fs.read_errors(path) as error:
            if on_error is None:
                error.add_note(f'While reading {fs.location(path)}.')
                raise
            on_error(path.name, error)
            return None

    def read_manifest(self, *, on_error: _ReadErrorHandler | None = None) -> Manifest | None:
        """Return raw declarations, or None for absent, empty or skipped files."""
        path = find_manifest_path(self.root)
        if path is None or not (text := self._read_text(path, on_error)):
            return None
        try:
            return parse_manifest(text)
        except ValueError as error:
            if on_error is None:
                error.add_note(f'While reading {fs.location(path)}.')
                raise
            on_error(path.name, error)
            return None

    def _log_collab_id_warning(self, issue: CollabIDIssue) -> None:
        _LOGGER.warning('%s / %s: %s Collab ID', self.source.path, COLLAB_ID_FILENAME, issue)

    def read_collab_id(
        self,
        *,
        on_warning: Callable[[CollabIDIssue], None] | None = None,
        on_error: _ReadErrorHandler | None = None,
    ) -> str | None:
        """Read the full trimmed ID, reporting empty or multiline values."""
        path = find_collab_id_path(self.root)
        if path is None or (text := self._read_text(path, on_error)) is None:
            return None
        if on_warning is None:
            on_warning = self._log_collab_id_warning
        return parse_collab_id(text, on_warning=on_warning)

    def iter_map_files(
        self, *, on_error: Callable[[OSError], None] | None = None
    ) -> Iterator[content.ContentPath]:
        """Discover relative paths without constructing maps or reading layouts."""
        if on_error is None:
            return content.iter_map_files(self.root)
        return content.iter_map_files(self.root, on_error=on_error)

    def iter_maps(self) -> Iterator[ModMap]:
        for path in self.iter_map_files():
            yield ModMap(path, self.source)

    def read_dialogs(
        self,
        *,
        languages: Collection[str] | None = None,
        on_error: Callable[[dialog.DialogReadError], None] | None = None,
    ) -> dict[str, dialog.Dialog]:
        """Read raw definitions now for later merging and evaluation."""
        files = content.iter_dialog_files(self.root, languages=languages, on_error=on_error)
        return dialog.load_files(files, mode='raw', on_error=on_error)
