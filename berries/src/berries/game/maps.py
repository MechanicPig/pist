"""Map assets bound to their physical content sources."""

from abc import ABC, abstractmethod
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
lazy from collections.abc import Generator
lazy from contextlib import AbstractContextManager
lazy from pathlib import Path
lazy from typing import IO, Annotated

lazy from pydantic import AfterValidator

lazy import berries.filesystem as fs

from .content import BadContentEntry, open_root, validate_map_file_path
lazy from .content import ContentPath
lazy from .mods.local import LocalMod


def runtime_room_name(name: str, *, everest_room_tags: bool = True) -> str:
    """Derive LevelData.Name from the raw map room, before matching save IDs."""
    if everest_room_tags:
        name = name.partition(':')[0]
    return name.removeprefix('lvl_')


def _map_file_path(path: ContentPath) -> ContentPath:
    validate_map_file_path(path)
    return path


type MapFilePath = Annotated[ContentPath, AfterValidator(_map_file_path)]


@dataclass(frozen=True, slots=True)
class Map(ABC):
    """One map asset with an exact virtual path and source-specific reading."""

    file_path: ContentPath

    def __post_init__(self) -> None:
        validate_map_file_path(self.file_path)

    @property
    def campaign_dir(self) -> ContentPath:
        """Return this map's campaign directory without reading its source."""
        return self.file_path.parent

    @contextmanager
    def open(self) -> Generator[IO[bytes]]:
        """Open the map as a binary stream and close it before closing its source."""
        try:
            with self.open_root() as root, (root / self.file_path).open('rb') as stream:
                yield stream
        except BadContentEntry as error:
            raise ValueError(f'Invalid content source for map: {self.file_path!r}') from error
        except OSError as error:
            raise ValueError(f'Cannot read map {self.file_path!r}: {error}') from error

    @abstractmethod
    def open_root(self) -> AbstractContextManager[fs.FSPath]:
        """Open the content tree that supplies this asset."""


@dataclass(frozen=True, slots=True)
class VanillaMap(Map):
    """One original-game map supplied by a Content directory."""

    content_dir: Path

    def open_root(self) -> AbstractContextManager[Path]:
        return nullcontext(self.content_dir)


@dataclass(frozen=True, slots=True)
class ModMap(Map):
    """One map read directly from a local Mod directory or archive."""

    mod: LocalMod

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.mod, LocalMod):
            raise TypeError('ModMap requires a LocalMod as its source.')

    def open_root(self) -> AbstractContextManager[fs.FSPath]:
        return open_root(self.mod.path)


def campaign_dir_for_map_file(map_file: ContentPath) -> ContentPath:
    """Return the ``Maps``-relative campaign directory for one map file."""
    validate_map_file_path(map_file)
    return map_file.parent
