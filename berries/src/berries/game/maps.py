"""Scanned map assets."""

import re
from abc import ABC, abstractmethod
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, cast

from pydantic import AfterValidator

from .content import MAPS_DIR, BadContentEntry, ContentEntry, ContentPath, DirContentEntry
from .dialog import key_from_map_file

if TYPE_CHECKING:
    from .mods import InstalledMod

MAP_SIDE_SUFFIX_PATTERN = re.compile(r'-(?P<side>[BC])$')
type MapSideSuffix = Literal['B', 'C']


def _validate_map_file_path(path: ContentPath) -> None:
    parts = path.parts
    if len(parts) < 2 or parts[0] != MAPS_DIR.name or path.suffix != '.bin':
        raise ValueError(f'Not a map file path: {path!r}')


def _map_file_path(path: ContentPath) -> ContentPath:
    _validate_map_file_path(path)
    return path


type MapFilePath = Annotated[ContentPath, AfterValidator(_map_file_path)]


@dataclass(frozen=True, slots=True)
class Map(ABC):
    """One map asset with an exact virtual path and source-specific reading."""

    file_path: ContentPath

    def __post_init__(self) -> None:
        _validate_map_file_path(self.file_path)

    @property
    def dialog_key(self) -> str:
        """Return the Dialog key for this exact map file, without side grouping."""
        return key_from_map_file(self.file_path)

    @property
    def campaign_dir(self) -> ContentPath:
        """Return this map's campaign directory without reading its source."""
        return self.file_path.parent

    @contextmanager
    def open(self) -> Generator[ContentEntry]:
        """Yield this map's file entry and close its source when the context exits."""
        try:
            with self._open_root() as root:
                yield map_entry(root, self.file_path)
        except BadContentEntry as error:
            raise ValueError(f'Invalid content source for map: {self.file_path!r}') from error
        except OSError as error:
            raise ValueError(f'Cannot read map {self.file_path!r}: {error}') from error

    @abstractmethod
    def _open_root(self) -> ContentEntry:
        """Open the content tree that supplies this asset for a bounded operation."""


@dataclass(frozen=True, slots=True)
class VanillaMap(Map):
    """One original-game map supplied by a Content directory."""

    content_dir: Path

    def _open_root(self) -> DirContentEntry:
        return DirContentEntry(self.content_dir)


@dataclass(frozen=True, slots=True)
class ModMap(Map):
    """One Mod map bound to its installed package."""

    mod: InstalledMod

    def _open_root(self) -> ContentEntry:
        return self.mod.open()


def campaign_dir_for_map_file(map_file: ContentPath) -> ContentPath:
    """Return the ``Maps``-relative campaign directory for one map file."""
    return _map_file_path(map_file).parent


def split_map_side_suffix(
    map_file: ContentPath,
) -> tuple[ContentPath, MapSideSuffix | None]:
    """Split a ``-B`` or ``-C`` map suffix from its base map file."""
    match = MAP_SIDE_SUFFIX_PATTERN.search(map_file.stem)
    if match is None:
        return map_file, None
    suffix = cast(MapSideSuffix, match['side'])
    return map_file.with_stem(map_file.stem[: match.start()]), suffix


def map_entry(root: ContentEntry, file: str | PathLike[str]) -> ContentEntry:
    entry = root / file
    if not entry.is_file():
        raise ValueError(f'Map file does not exist in {root.root!r}: {file!r}')
    return entry
