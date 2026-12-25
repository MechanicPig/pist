"""Read decoded maps from game content, Mod directories, and Mod archives."""

from contextlib import nullcontext
lazy from collections.abc import Callable
lazy from contextlib import AbstractContextManager
lazy from pathlib import Path

from berries.game.content import BadContentEntry, ContentPath, open_root
lazy from berries.game.maps import Map
lazy from berries.types import StrPath

from .binary.reader import parse_map_bin
lazy from .model import MapData, RoomConflictResolver

type MapDecodeObserver = Callable[[int], AbstractContextManager[object, None]]


def load_map_data(
    map_file: Map,
    *,
    observe_decode: MapDecodeObserver | None = None,
    on_conflict: RoomConflictResolver | None = None,
) -> MapData:
    """Decode an active map. An observer receives the byte count before decoding."""
    with map_file.open() as file:
        data = file.read()
    with nullcontext() if observe_decode is None else observe_decode(len(data)):
        return parse_map_bin(data, allow_trailing=True, on_conflict=on_conflict)


def load_map_data_from_path(
    path: Path, map_file: StrPath, *, on_conflict: RoomConflictResolver | None = None
) -> MapData:
    """Decode one map from a content directory or archive, allowing trailing payload."""
    try:
        with open_root(path) as root:
            data = (root / ContentPath(map_file)).read_bytes()
    except BadContentEntry as error:
        raise ValueError(f'Invalid map package path: {path!r}') from error
    except OSError as error:
        raise ValueError(f'Cannot read map {map_file!r} from {path!r}: {error}') from error
    return parse_map_bin(data, allow_trailing=True, on_conflict=on_conflict)
