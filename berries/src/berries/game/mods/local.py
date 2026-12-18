"""Local Mod packages and their metadata, independent of installation scanning."""

from collections.abc import Callable, Generator, Iterator
from contextlib import AbstractContextManager, contextmanager
from functools import cached_property
from logging import getLogger
from pathlib import Path
from typing import Literal

import yaml

import berries.filesystem as fs
from berries.game import content, dialog, everest
from berries.game.maps import ModMap
from berries.types import StrPath

_LOGGER = getLogger(__name__)

try:
    from yaml import CBaseLoader as _BaseLoader
except ImportError:
    from yaml import BaseLoader as _BaseLoader

COLLAB_ID_FILENAME = 'CollabUtils2CollabID.txt'
MODS_DIRNAME = 'Mods'
MANIFEST_FILENAME = 'everest.yaml'
MANIFEST_FALLBACK_FILENAME = 'everest.yml'
MANIFEST_FILENAMES = (MANIFEST_FILENAME, MANIFEST_FALLBACK_FILENAME)
IGNORED_DEPENDENCY_NAMES = frozenset({'Celeste', 'Everest', 'EverestCore'})


type CollabIDIssue = Literal['empty', 'multiline']


def parse_collab_id(
    text: str,
    *,
    source: Path,
    on_notice: Callable[[CollabIDIssue], None] | None = None,
) -> str | None:
    """Trim a BOM-decoded text file with universal newlines, keeping all ID lines."""
    value = text.strip()
    if value and '\n' not in value:
        return value
    issue: CollabIDIssue = 'multiline' if value else 'empty'
    if on_notice is None:
        _LOGGER.warning('%s / %s: %s Collab ID', source, COLLAB_ID_FILENAME, issue)
    else:
        on_notice(issue)
    return value or None


def parse_manifest(text: str) -> everest.Manifest:
    """Parse Everest metadata without assuming a filename or a package location."""
    try:
        parsed = yaml.load(text, Loader=_BaseLoader)
    except yaml.YAMLError as error:
        raise ValueError(f'Invalid Everest manifest YAML: {error}') from error
    return everest.MANIFEST_ADAPTER.validate_python(parsed, by_alias=True, by_name=False)


def _find_child(root: fs.FileSystemPath, name: str) -> fs.FileSystemPath | None:
    if not root.is_dir():
        return None
    path = root.joinpath(name)
    return path if path.is_file() else None


def find_manifest(root: fs.FileSystemPath) -> fs.FileSystemPath | None:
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


def find_collab_id(root: fs.FileSystemPath) -> fs.FileSystemPath | None:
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

    def open_root(self) -> AbstractContextManager[fs.FileSystemPath]:
        return content.open_root(self.path)

    def read_manifest(self) -> everest.Manifest | None:
        with self.open_root() as root:
            if (path := find_manifest(root)) is None:
                return None
            try:
                return parse_manifest(path.read_text(encoding='utf-8-sig'))
            except ValueError as error:
                error.add_note(f'While reading {fs.location(path)}.')
                raise

    def read_collab_id(self) -> str | None:
        """Return the full trimmed ID, logging a warning for empty or multiline files."""
        with self.open_root() as root:
            if (path := find_collab_id(root)) is None:
                return None
            return parse_collab_id(path.read_text(encoding='utf-8-sig'), source=self.path)

    def iter_maps(self) -> Iterator[ModMap]:
        with self.open_root() as root:
            for path in content.iter_map_files(root):
                yield ModMap(path, self)

    @contextmanager
    def _open_dialog_files(self) -> Generator[Iterator[fs.ReadableFile]]:
        with self.open_root() as root:
            yield content.iter_dialog_files(root)

    @cached_property
    def dialogs(self) -> dialog.Catalog:
        return dialog.Catalog.from_opener(self._open_dialog_files)


def is_mod_dependency(name: str) -> bool:
    """Return whether a manifest dependency belongs in the local Mod graph."""
    return name not in IGNORED_DEPENDENCY_NAMES
