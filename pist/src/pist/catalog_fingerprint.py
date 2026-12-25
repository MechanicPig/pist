"""Cheap physical signatures for Pist's rebuildable map catalog caches."""

from hashlib import sha256
from pathlib import Path
from stat import S_ISREG
lazy from collections.abc import Iterable

from berries.game import content
lazy import berries.filesystem as fs
lazy from berries.game.content import ContentPath
lazy from berries.game.maps import Map
lazy from berries.game.mods import LocalMod

_JOURNAL_REFS_VERSION = 1


def _entry_fingerprint(entry: fs.FSPath) -> str:
    """Encode the physical metadata used to invalidate Pist's map caches."""
    if isinstance(entry, Path):
        stat = entry.stat()
        if not S_ISREG(stat.st_mode):
            raise OSError(f'Path is not a regular file: {entry!r}')
        return f'{stat.st_size}:{stat.st_mtime_ns}'
    info = entry.zip_info
    return f'{info.CRC}:{info.compress_size}:{info.file_size}:{info.date_time}'


def journal_fingerprint(map_file: Map) -> str:
    """Return a cheap source fingerprint for one concrete lobby map resource."""
    path = map_file.file_path
    try:
        with map_file.open_root() as root:
            return f'{_JOURNAL_REFS_VERSION}:{_entry_fingerprint(root / path)}'
    except content.BadContentEntry as error:
        raise ValueError(f'Invalid content source for map: {path!r}') from error
    except OSError as error:
        raise ValueError(f'Cannot read map {path!r}: {error}') from error


def collab_journal_icon_fingerprint(mod: LocalMod, maps: Iterable[ContentPath]) -> str:
    """Return a fingerprint that changes when the source mod's maps change."""
    map_files = sorted(map_info for map_info in maps)
    digest = sha256()
    with mod.open() as reader:
        for map_file in map_files:
            entry = reader.root.joinpath(map_file)
            digest.update(f'{map_file}\0{_entry_fingerprint(entry)}\0'.encode())
    return digest.hexdigest()
