"""Read BinaryPacker maps and validate their binary structure."""

from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import IntEnum
from os import environ
from struct import unpack_from
from warnings import warn

from berries.game.map_data.model import (
    AttrValue,
    MapData,
    MapElement,
    RoomConflictResolver,
    named_room,
)

BIN_HEADER = 'CELESTE MAP'
MAX_DECODED_TEXT_SIZE = 64 * 1024 * 1024
MAX_LOOKUP_SIZE = 65_535
MAX_GAME_COUNT = 0x7FFF  # Celeste and Everest read counts as signed shorts.
MAX_STRING_BYTES = 0x7FFFFFFF  # BinaryReader reads a nonnegative Int32 byte length.
MAX_ELEMENT_COUNT = 1_000_000
DEFAULT_MAX_DEPTH = 32


class ValueTag(IntEnum):
    """BinaryPacker's one-byte attribute value discriminators."""

    BOOLEAN = 0
    BYTE = 1
    SHORT = 2
    INT = 3
    FLOAT = 4
    LOOKUP_STRING = 5
    STRING = 6
    RLE_STRING = 7


class BadMapBin(ValueError):
    """A map file is truncated, malformed, or exceeds parser safety limits."""


class MapStringDecodeWarning(UnicodeWarning):
    """A malformed UTF-8 string decoded with the game's replacement fallback."""

    def __init__(self, offset: int, raw: bytes) -> None:
        self.offset = offset
        self.raw = raw
        preview = raw[:64].hex() + ('…' if len(raw) > 64 else '')
        super().__init__(
            f'Invalid UTF-8 string at byte {offset}; decoded with replacement characters '
            f'to match BinaryReader. Raw bytes: {preview}'
        )


_map_warnings: ContextVar[list[MapStringDecodeWarning] | None] = ContextVar(
    '_map_warnings', default=None
)


@contextmanager
def map_string_warnings(
    report: Callable[[MapStringDecodeWarning], None] | None,
) -> Generator[None]:
    """Forward decoding diagnostics to a caller while preserving unrelated warnings."""
    if report is None:
        yield
        return
    captured: list[MapStringDecodeWarning] = []
    token = _map_warnings.set(captured)
    try:
        yield
    finally:
        _map_warnings.reset(token)
        for warning in captured:
            report(warning)


def resolve_room_conflict(
    name: str, old: MapElement, new: MapElement, resolver: RoomConflictResolver
) -> MapElement:
    result = resolver(old, new)
    if not isinstance(result, MapElement) or named_room(result) != name:
        raise BadMapBin(f'Invalid room conflict result: expected a level named {name!r}.')
    return result


def validate_room_tag(name: str) -> None:
    if name != 'level':
        raise BadMapBin(f'Expected a level element under levels, got {name!r}.')


def resolve_rooms(
    root: MapElement, on_conflicts: RoomConflictResolver | None, *, for_write: bool = False
) -> MapElement:
    for i, levels in enumerate(root.children):
        if levels.name == 'levels':
            break
    else:
        return root

    positions: dict[str, int] = {}
    children: list[MapElement] = []
    for child in levels.children:
        validate_room_tag(child.name)
        name = named_room(child)
        position = positions.get(name) if name is not None else None
        if position is None:
            if name is not None:
                positions[name] = len(children)
            children.append(child)
        elif for_write:
            raise BadMapBin(f'Duplicate room name: {name!r}.')
        elif on_conflicts is not None:
            assert name is not None
            children[position] = resolve_room_conflict(
                name, children[position], child, on_conflicts
            )
    if len(children) == len(levels.children):
        return root
    root_children = list(root.children)
    root_children[i] = replace(levels, children=children)
    return replace(root, children=root_children)


def depth_limit(max_depth: int | None) -> int:
    if max_depth is None:
        try:
            max_depth = int(environ.get('BERRIES_MAX_MAP_DEPTH', str(DEFAULT_MAX_DEPTH)))
        except ValueError as error:
            raise ValueError('BERRIES_MAX_MAP_DEPTH must be a positive integer.') from error
    if type(max_depth) is not int or max_depth < 1:
        raise ValueError('Map depth limit must be a positive integer.')
    return max_depth


@dataclass(slots=True)
class _ElementFrame:
    """An element whose remaining child payload has not yet been decoded."""

    name: str
    attrs: Mapping[str, AttrValue]
    children: list[MapElement]
    remaining_children: int


class BinReader:
    """Bounds-checked little-endian reader for BinaryPacker primitives."""

    def __init__(self, data: bytes, *, max_depth: int | None = None, offset: int = 0) -> None:
        self._data = data
        self.max_depth = depth_limit(max_depth)
        self.offset = offset
        self._element_count = 0
        self._decoded_text_size = 0

    def read_map(self, *, allow_trailing: bool) -> tuple[str, MapElement]:
        """Decode a complete BinaryPacker map file."""
        pkg, lookup = self.read_header()
        root = self.read_element(lookup, depth=0)
        self.validate_trailing(allow_trailing)
        return pkg, root

    def read_map_meta(self, *, allow_trailing: bool) -> dict[str, AttrValue]:
        """Read only the root ``meta`` element while skipping all other map data."""
        _, lookup = self.read_header()
        root_name, attr_count = self.read_element_header(lookup, depth=0)
        if root_name != 'Map':
            raise BadMapBin(f'Unexpected map root element: {root_name!r}.')
        self.skip_attrs(lookup, attr_count)
        meta: dict[str, AttrValue] = {}
        for _ in range(self.read_u16()):
            name, attr_count = self.read_element_header(lookup, depth=1)
            if name == 'meta':
                meta = self.read_attrs(lookup, attr_count)
                if allow_trailing:
                    return meta
                self.skip_children(lookup, depth=1)
            else:
                self.skip_attrs(lookup, attr_count)
                self.skip_children(lookup, depth=1)
        self.validate_trailing(allow_trailing)
        return meta

    def read_header(self) -> tuple[str, list[str]]:
        """Read the common BinaryPacker header and string lookup table."""
        return self.read_prefix(), self.read_table()

    def read_prefix(self) -> str:
        if self.read_string() != BIN_HEADER:
            raise BadMapBin('Invalid map header.')
        return self.read_string()

    def read_table(self) -> list[str]:
        return [self.read_string() for _ in range(self.read_u16())]

    def validate_map(self) -> None:
        """Validate writable BinaryPacker structure without constructing a map tree."""
        _, lookup = self.read_header()
        if len(lookup) > MAX_GAME_COUNT:
            raise BadMapBin('String table exceeds the game’s signed 16-bit count.')
        name, count = self.read_element_header(lookup, depth=0)
        if name != 'Map':
            raise BadMapBin(f'Unexpected map root element: {name!r}.')
        self.scan_attrs(lookup, count)
        self.skip_children(lookup, depth=0, validate=True)
        self.validate_trailing(False)

    def validate_trailing(self, allow_trailing: bool) -> None:
        """Reject unconsumed bytes unless the caller explicitly allows them."""
        if self.offset != len(self._data) and not allow_trailing:
            raise BadMapBin('Unexpected trailing data after map root element.')

    def read_element(self, lookup: Sequence[str], *, depth: int) -> MapElement:
        """Decode one element and its descendants within the nesting safety limit."""
        pending = [self.read_element_frame(lookup, depth=depth)]
        while True:
            frame = pending[-1]
            if frame.remaining_children:
                frame.remaining_children -= 1
                pending.append(self.read_element_frame(lookup, depth=depth + len(pending)))
                continue
            element = MapElement(frame.name, frame.attrs, frame.children or ())
            del pending[-1]
            if not pending:
                return element
            pending[-1].children.append(element)

    def read_element_frame(self, lookup: Sequence[str], *, depth: int) -> _ElementFrame:
        """Read an element's attributes and the number of child payloads it owns."""
        name, attr_count = self.read_element_header(lookup, depth=depth)
        attrs = self.read_attrs(lookup, attr_count)
        return _ElementFrame(name, attrs, [], self.read_u16())

    def read_element_header(self, lookup: Sequence[str], *, depth: int) -> tuple[str, int]:
        """Read one element's name and attribute count, enforcing parser limits."""
        if depth >= self.max_depth:
            raise BadMapBin(f'Map element nesting exceeds {self.max_depth} levels.')
        self._element_count += 1
        if self._element_count > MAX_ELEMENT_COUNT:
            raise BadMapBin(f'Map element count exceeds {MAX_ELEMENT_COUNT}.')
        return self.read_lookup(lookup), self.read_u8()

    def read_attrs(self, lookup: Sequence[str], count: int) -> dict[str, AttrValue]:
        """Decode ``count`` BinaryPacker attributes."""
        return {self.read_lookup(lookup): self.read_value(lookup) for _ in range(count)}

    def skip_attrs(self, lookup: Sequence[str], count: int) -> None:
        """Skip ``count`` attributes without decoding their values."""
        lookup_stop = len(lookup)
        for _ in range(count):
            self.skip_lookup(lookup_stop)
            self.skip_value()

    def skip_children(self, lookup: Sequence[str], *, depth: int, validate: bool = False) -> None:
        """Skip all children belonging to the current element."""
        read_count = self.read_child_count if validate else self.read_u16
        skip_attrs = self.scan_attrs if validate else self.skip_attrs
        pending = [read_count()]
        while pending:
            if not pending[-1]:
                pending.pop()
                continue
            pending[-1] -= 1
            _, attr_count = self.read_element_header(lookup, depth=depth + len(pending))
            skip_attrs(lookup, attr_count)
            pending.append(read_count())

    def read_child_count(self) -> int:
        count = self.read_i16()
        if count < 0:
            raise BadMapBin('Invalid negative child count.')
        return count

    def scan_attrs(
        self, lookup: Sequence[str], count: int, *, capture: str | None = None
    ) -> AttrValue | None:
        """Verify attribute encodings, decoding a value only if its name matches capture."""
        names: set[str] = set()
        result = None
        lookup_stop = len(lookup)
        for _ in range(count):
            name = self.read_lookup(lookup)
            if name in names:
                raise BadMapBin(f'Duplicate element attribute {name!r}.')
            names.add(name)
            if name == capture:
                result = self.read_value(lookup)
            else:
                self.skip_value(lookup_stop)
        return result

    def read_value(self, lookup: Sequence[str]) -> AttrValue:
        """Decode a value after its one-byte BinaryPacker type tag."""
        match self.read_u8():
            case ValueTag.BOOLEAN:
                return self.read_u8() != 0
            case ValueTag.BYTE:
                return self.read_u8()
            case ValueTag.SHORT:
                return self.read_i16()
            case ValueTag.INT:
                return self.read_i32()
            case ValueTag.FLOAT:
                return self.read_f32()
            case ValueTag.LOOKUP_STRING:
                return self.read_lookup(lookup)
            case ValueTag.STRING:
                return self.read_string()
            case ValueTag.RLE_STRING:
                return self.read_rle_string()
            case type_id:
                raise BadMapBin(f'Unknown BinaryPacker value type: {type_id}.')

    def skip_value(self, lookup_stop: int | None = None) -> None:
        """Consume one BinaryPacker attribute value without constructing it."""
        match self.read_u8():
            case ValueTag.LOOKUP_STRING if lookup_stop is not None:
                self.skip_lookup(lookup_stop)
            case ValueTag.BOOLEAN | ValueTag.BYTE:
                self.skip_bytes(1)
            case ValueTag.SHORT:
                self.skip_bytes(2)
            case ValueTag.INT | ValueTag.FLOAT:
                self.skip_bytes(4)
            case ValueTag.LOOKUP_STRING:
                self.skip_bytes(2)
            case ValueTag.STRING:
                length = self.read_varlen()
                if lookup_stop is not None:
                    self._reserve_decoded_text(length)
                self.skip_bytes(length)
            case ValueTag.RLE_STRING if lookup_stop is not None:
                length = self.read_i16()
                if length < 0 or length % 2:
                    raise BadMapBin('Invalid RLE payload length.')
                offset = self._consume(length)
                self._reserve_decoded_text(sum(memoryview(self._data)[offset : self.offset : 2]))
            case ValueTag.RLE_STRING:
                self.skip_bytes(self.read_u16())
            case type_id:
                raise BadMapBin(f'Unknown BinaryPacker value type: {type_id}.')

    def read_lookup(self, lookup: Sequence[str]) -> str:
        """Return a string-table entry referenced by an unsigned short index."""
        index = self.read_u16()
        try:
            return lookup[index]
        except IndexError:
            raise BadMapBin(f'String-table index out of range: {index}.') from None

    def skip_lookup(self, stop: int) -> None:
        """Consume a string-table index and reject indices at or above stop."""
        index = self.read_u16()
        if index >= stop:
            raise BadMapBin(f'String-table index out of range: {index}.')

    def read_rle_string(self) -> str:
        """Decode BinaryPacker's count-byte RLE string representation."""
        length = self.read_u16()
        if length % 2:
            raise BadMapBin('RLE payload length must be even.')
        decoded = bytearray()
        for _ in range(length // 2):
            times = self.read_u8()
            char = self.read_u8()
            self._reserve_decoded_text(times)
            decoded.extend(bytes((char,)) * times)
        # BinaryPacker's RLE format casts each byte to a char; it is not UTF-8.
        return decoded.decode('latin1')

    def read_string(self) -> str:
        """Read a length-prefixed string using BinaryReader's UTF-8 replacement fallback."""
        length = self.read_varlen()
        self._reserve_decoded_text(length)
        offset = self.offset
        raw = self.read_bytes(length)
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            diagnostic = MapStringDecodeWarning(offset, raw)
            if (captured := _map_warnings.get()) is None:
                warn(diagnostic, stacklevel=2)
            else:
                captured.append(diagnostic)
            return raw.decode('utf-8', errors='replace')

    def read_varlen(self) -> int:
        """Read the little-endian base-128 length encoding used by BinaryPacker."""
        value = 0
        multiplier = 1
        for _ in range(5):
            byte = self.read_u8()
            value += (byte & 0x7F) * multiplier
            if byte < 0x80:
                if value > MAX_STRING_BYTES:
                    raise BadMapBin('String byte length exceeds the signed 32-bit range.')
                return value
            multiplier *= 0x80
        raise BadMapBin('Variable-length integer exceeds five bytes.')

    def read_u8(self) -> int:
        """Read one unsigned byte."""
        return self._data[self._consume(1)]

    def read_u16(self) -> int:
        """Read one little-endian unsigned short."""
        return unpack_from('<H', self._data, self._consume(2))[0]

    def read_i16(self) -> int:
        """Read one little-endian signed short."""
        return unpack_from('<h', self._data, self._consume(2))[0]

    def read_i32(self) -> int:
        """Read one little-endian signed long."""
        return unpack_from('<i', self._data, self._consume(4))[0]

    def read_f32(self) -> float:
        """Read one little-endian IEEE-754 single-precision float."""
        return unpack_from('<f', self._data, self._consume(4))[0]

    def read_bytes(self, length: int) -> bytes:
        """Read an exact byte count, rejecting truncated input."""
        offset = self._consume(length)
        return self._data[offset : offset + length]

    def skip_bytes(self, length: int) -> None:
        """Consume an exact byte count without creating a temporary slice."""
        self._consume(length)

    def _consume(self, length: int) -> int:
        """Advance by ``length`` bytes and return the former offset."""
        end = self.offset + length
        if end > len(self._data):
            raise BadMapBin('Unexpected end of map file.')
        offset = self.offset
        self.offset = end
        return offset

    def _reserve_decoded_text(self, size: int) -> None:
        """Reject strings whose total decoded payload exceeds the map safety limit."""
        self._decoded_text_size += size
        if self._decoded_text_size > MAX_DECODED_TEXT_SIZE:
            raise BadMapBin(f'Decoded text exceeds {MAX_DECODED_TEXT_SIZE} byte limit.')


def parse_map_bin(
    data: bytes,
    *,
    allow_trailing: bool = False,
    max_depth: int | None = None,
    on_conflicts: RoomConflictResolver | None = None,
) -> MapData:
    """Decode a map with a configurable level limit including the root element.

    An explicit max_depth overrides BERRIES_MAX_MAP_DEPTH; otherwise the environment
    setting or DEFAULT_MAX_DEPTH is used. Exceeding the limit raises BadMapBin.
    """
    return MapData.from_bin(
        data, allow_trailing=allow_trailing, max_depth=max_depth, on_conflicts=on_conflicts
    )


def parse_map_meta(
    data: bytes, *, allow_trailing: bool = False, max_depth: int | None = None
) -> dict[str, AttrValue]:
    """Read metadata within a configurable level limit, including the root element.

    With allow_trailing, return as soon as root metadata is found; unread payload
    is not validated. Otherwise, validate the complete map structure.
    The depth limit follows the same argument/environment/default priority as
    parse_map_bin.
    """
    return BinReader(data, max_depth=max_depth).read_map_meta(allow_trailing=allow_trailing)
