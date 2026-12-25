"""Inspect and edit BinaryPacker rooms without decoding the whole map."""

from collections.abc import MutableMapping
from dataclasses import dataclass, replace
from struct import Struct
lazy from collections.abc import Generator, Iterator
lazy from types import TracebackType
lazy from typing import Self

from collex import OrderedDict

from berries.file_io import read_binary, write_binary
from berries.game.map_data.model import MapData, MapElement, named_room
lazy from berries.game.map_data.model import RoomConflictResolver
lazy from berries.types import BinaryFile

from .reader import BadMapBin, BinReader, resolve_room_conflict, validate_room_tag
from .writer import BinWriter, child_count

_SHORT = Struct('<h')


@dataclass(frozen=True, slots=True)
class _Span:
    start: int
    end: int


class BinMapRooms(MutableMapping[str, MapElement]):
    """Rooms keyed by their exact names, with lazy reads and staged edits."""

    def __init__(self, file: BinMapFile, on_conflict: RoomConflictResolver | None) -> None:
        self._file = file
        self._children: OrderedDict[str, _Span | MapElement] = OrderedDict()
        self._changed = False
        self._revision = 0
        for name, span in file._scan_rooms():  # noqa: SLF001
            self._register(name, span, on_conflict)

    def _register(self, name: str, span: _Span, on_conflict: RoomConflictResolver | None) -> None:
        if (old := self._children.get(name)) is not None:
            if on_conflict is not None:
                previous = self._decode(old)
                incoming = self._decode(span)
                chosen = resolve_room_conflict(name, previous, incoming, on_conflict)
                self._children[name] = replace(chosen, attrs=frozendict(**chosen.attrs))
            self._changed = True
            return

        self._children[name] = span

    def __iter__(self) -> Iterator[str]:
        self._file._validate_open()  # noqa: SLF001
        revision = self._revision
        for key in self._children:
            yield key
            self._file._validate_open()  # noqa: SLF001
            if revision != self._revision:
                raise RuntimeError('Room order changed during iteration.')

    def __len__(self) -> int:
        self._file._validate_open()  # noqa: SLF001
        return len(self._children)

    def __contains__(self, key: object) -> bool:
        self._file._validate_open()  # noqa: SLF001
        return isinstance(key, str) and key in self._children

    def __getitem__(self, key: str) -> MapElement:
        self._file._validate_open()  # noqa: SLF001
        return self._decode(self._children[key])

    def _decode(self, value: _Span | MapElement) -> MapElement:
        if isinstance(value, _Span):
            return self._file._read_element(value.start, depth=2)  # noqa: SLF001
        return value

    def __setitem__(self, key: str, room: MapElement) -> None:
        self._file._validate_open()  # noqa: SLF001
        name = _room_name(room)
        if key != name:
            raise BadMapBin(f'Room key {key!r} does not match its name {name!r}.')
        exists = key in self._children
        self._children[key] = replace(room, attrs=frozendict(**room.attrs))
        self._changed = True
        if not exists:
            self._mark_structure_changed()

    def __delitem__(self, key: str) -> None:
        self._file._validate_open()  # noqa: SLF001
        del self._children[key]
        self._mark_structure_changed()

    def insert_before(self, anchor: str, room: MapElement, /) -> str:
        """Insert a new room before an existing room and return its name."""
        if anchor not in self:
            raise KeyError(anchor)
        name = _room_name(room)
        if name in self._children:
            raise BadMapBin(f'Duplicate room name: {name!r}.')
        self._children.insert_before(anchor, name, replace(room, attrs=frozendict(**room.attrs)))
        self._mark_structure_changed()
        return name

    def rename(self, old: str, new: str, /) -> None:
        """Change a room's name while retaining its position."""
        self._file._validate_open()  # noqa: SLF001
        value = self._children[old]
        if not isinstance(new, str):
            raise TypeError('Expected a string room name.')
        if old == new:
            return
        if new in self._children:
            raise BadMapBin(f'Duplicate room name: {new!r}.')
        room = self._decode(value)
        renamed = replace(room, attrs=frozendict(**{**room.attrs, 'name': new}))
        self._children.rename_key(old, new)
        self._children[new] = renamed
        self._mark_structure_changed()

    def move(self, key: str, /, *, before: str | None = None) -> None:
        """Move a room before another room, or to the end when before is omitted."""
        if key not in self:
            raise KeyError(key)
        if before is not None and before not in self:
            raise KeyError(before)
        if key == before:
            return
        if self._children.peek_after(key, None) == before:
            return
        if before is not None:
            self._children.move_before(key, before)
        else:
            self._children.move_to_end(key)
        self._mark_structure_changed()

    def clear(self) -> None:
        """Remove every room."""
        self._file._validate_open()  # noqa: SLF001
        if not self._children:
            return
        self._children.clear()
        self._mark_structure_changed()

    def _mark_structure_changed(self) -> None:
        self._changed = True
        self._revision += 1

    def _close(self) -> None:
        self._children.clear()

    def _encode(self, writer: BinWriter, data: memoryview, *, max_depth: int) -> None:
        writer.append(child_count(len(self._children)))
        for value in self._children.values():
            if isinstance(value, _Span):
                writer.append(data[value.start : value.end])
            else:
                writer.element(value, depth=2, max_depth=max_depth)


def _room_name(room: MapElement) -> str:
    if not isinstance(room, MapElement):
        raise TypeError('Expected a MapElement.')
    if room.name != 'level':
        raise BadMapBin(f'Expected a level element, got {room.name!r}.')
    name = named_room(room)
    if name is None:
        raise BadMapBin('Expected a string name on the level element.')
    return name


class BinMapFile:
    """Open a snapshot of one BIN and edit rooms in its first levels node.

    Opening reads the source bytes and string table. The first access to rooms
    indexes all of them. Dereferencing a room key decodes its subtree. Writes
    leave this session open with pending edits.
    """

    def __init__(
        self,
        data: bytes,
        /,
        *,
        max_depth: int | None = None,
        on_conflict: RoomConflictResolver | None = None,
    ) -> None:
        reader = BinReader(data, max_depth=max_depth)
        self._package = reader.read_prefix()
        self._table_count_offset = reader.offset
        self._lookup = reader.read_table()
        self._root_start = reader.offset
        self._max_depth = reader.max_depth
        self._data = data
        self._root_child_count_offset = 0
        self._levels_child_count_offset = 0
        self._levels_end = 0
        self._closed = False
        self._on_conflict = on_conflict
        self._rooms: BinMapRooms | None = None
        self._rooms_error: Exception | None = None
        self._indexing_rooms = False

    @classmethod
    def open(
        cls,
        source: BinaryFile,
        /,
        *,
        max_depth: int | None = None,
        on_conflict: RoomConflictResolver | None = None,
    ) -> Self:
        """Snapshot a path or borrowed binary stream from its current position."""
        return cls(read_binary(source), max_depth=max_depth, on_conflict=on_conflict)

    @property
    def rooms(self) -> BinMapRooms:
        """Return the room mapping, building its index on the first access."""
        self._validate_open()
        if self._rooms_error is not None:
            raise self._rooms_error
        if self._rooms is None:
            if self._indexing_rooms:
                raise RuntimeError('Room index is already being built.')
            self._indexing_rooms = True
            try:
                rooms = BinMapRooms(self, self._on_conflict)
                self._validate_open()
            except Exception as error:
                if not self._closed:
                    self._rooms_error = error
                raise
            finally:
                self._indexing_rooms = False
            self._rooms = rooms
        return self._rooms

    @property
    def package(self) -> str:
        return self._package

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        """Discard pending edits and release the snapshot."""
        if self._rooms is not None:
            self._rooms._close()  # noqa: SLF001
            self._rooms = None
        self._rooms_error = None
        self._data = b''
        self._lookup = ()
        self._closed = True

    def __enter__(self) -> Self:
        self._validate_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _validate_open(self) -> None:
        if self._closed:
            raise ValueError('Binary map file is closed.')

    def _find_root_child(self, target: str) -> tuple[BinReader, int, int | None, int]:
        reader = BinReader(self._data, max_depth=self._max_depth, offset=self._root_start)
        lookup = self._lookup
        name, attrs = reader.read_element_header(lookup, depth=0)
        if name != 'Map':
            raise BadMapBin(f'Unexpected map root element: {name!r}.')
        reader.scan_attrs(lookup, attrs)
        count_offset = reader.offset
        for _ in range(reader.read_child_count()):
            start = reader.offset
            name, attrs = reader.read_element_header(lookup, depth=1)
            if name == target:
                return reader, count_offset, start, attrs
            reader.scan_attrs(lookup, attrs)
            reader.skip_children(lookup, depth=1, validate=True)
        reader.validate_trailing(False)
        return reader, count_offset, None, 0

    def _scan_rooms(self) -> Generator[tuple[str, _Span]]:
        reader, self._root_child_count_offset, start, attrs = self._find_root_child('levels')
        if start is None:
            return
        lookup = self._lookup
        reader.scan_attrs(lookup, attrs)
        self._levels_child_count_offset = reader.offset
        for _ in range(reader.read_child_count()):
            start = reader.offset
            name, attrs = reader.read_element_header(lookup, depth=2)
            validate_room_tag(name)
            room_name = reader.scan_attrs(lookup, attrs, capture='name')
            if not isinstance(room_name, str):
                raise BadMapBin('Expected a string name on the level element.')
            reader.skip_children(lookup, depth=2, validate=True)
            yield room_name, _Span(start, reader.offset)
        self._levels_end = reader.offset

    def _read_element(self, offset: int, *, depth: int) -> MapElement:
        reader = BinReader(self._data, max_depth=self._max_depth, offset=offset)
        return reader.read_element(self._lookup, depth=depth)

    def read_meta(self) -> MapElement | None:
        """Decode the first root metadata subtree."""
        self._validate_open()
        _, _, start, _ = self._find_root_child('meta')
        return None if start is None else self._read_element(start, depth=1)

    def read(self) -> MapData:
        """Decode a complete map including any pending room edits."""
        rooms = self.rooms
        data = self._edited_bin(rooms) if rooms._changed else self._data  # noqa: SLF001
        return MapData.from_bin(data, max_depth=self._max_depth)

    def write(self, target: BinaryFile, /) -> None:
        """Write the edited map, retaining the bytes of unchanged subtrees."""
        write_binary(target, self._edited_bin(self.rooms))

    def _edited_bin(self, rooms: BinMapRooms) -> bytes:
        if not rooms._changed:  # noqa: SLF001
            BinReader(self._data, max_depth=self._max_depth).validate_map()
            return self._data

        data = memoryview(self._data)
        writer = BinWriter(self._lookup)
        start = self._root_start
        if self._levels_child_count_offset:
            offset = self._levels_child_count_offset
            writer.append(data[start:offset])
            rooms._encode(writer, data, max_depth=self._max_depth)  # noqa: SLF001
            writer.append(data[self._levels_end :])
        elif rooms:
            offset = self._root_child_count_offset
            (count,) = _SHORT.unpack_from(data, offset)
            writer.append(data[start:offset])
            writer.append(child_count(count + 1))
            writer.append(data[offset + _SHORT.size :])
            writer.append(writer.index('levels') + b'\x00')
            rooms._encode(writer, data, max_depth=self._max_depth)  # noqa: SLF001
        else:
            writer.append(data[start:])

        count_offset = self._table_count_offset
        result = writer.finish_with_header(
            self._data[:count_offset], data[count_offset + _SHORT.size : start]
        )
        BinReader(result, max_depth=self._max_depth).validate_map()
        return result
