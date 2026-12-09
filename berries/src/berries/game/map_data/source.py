"""Read decoded maps from game content, Mod directories, and Mod archives."""

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from berries.file_io import StrPath
from berries.game.content import BadContentEntry, ContentEntry
from berries.game.maps import Map, map_entry

from .binary.reader import parse_map_bin
from .model import MapData, RoomConflictResolver

type MapDecodeObserver = Callable[[int], AbstractContextManager[object, None]]


def load_map_data(
    map_file: Map,
    *,
    observe_decode: MapDecodeObserver | None = None,
    on_conflicts: RoomConflictResolver | None = None,
) -> MapData:
    """Decode an active map. An observer receives the byte count before decoding."""
    with map_file.open() as entry:
        data = entry.read_bytes()
    with nullcontext() if observe_decode is None else observe_decode(len(data)):
        return parse_map_bin(data, allow_trailing=True, on_conflicts=on_conflicts)


def load_map_data_from_path(
    path: Path, map_file: StrPath, *, on_conflicts: RoomConflictResolver | None = None
) -> MapData:
    """Decode one map from a content directory or archive, allowing trailing payload."""
    try:
        with ContentEntry(path) as root:
            return parse_map_bin(
                map_entry(root, map_file).read_bytes(),
                allow_trailing=True,
                on_conflicts=on_conflicts,
            )
    except BadContentEntry as error:
        raise ValueError(f'Invalid map package path: {path!r}') from error
    except OSError as error:
        raise ValueError(f'Cannot read map {map_file!r} from {path!r}: {error}') from error
