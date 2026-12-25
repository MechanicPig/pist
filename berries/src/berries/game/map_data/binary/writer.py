"""Encode BinaryPacker nodes and extend a map's string table."""

from itertools import groupby
from struct import pack
lazy from collections.abc import Sequence

lazy from berries.game.map_data.model import AttrValue, MapData, MapElement

from .reader import (
    BIN_HEADER,
    MAX_ELEMENT_COUNT,
    MAX_GAME_COUNT,
    MAX_STRING_BYTES,
    BadMapBin,
    BinReader,
    ValueTag,
    depth_limit,
    resolve_rooms,
)


def _varlen(length: int) -> bytes:
    if length > MAX_STRING_BYTES:
        raise BadMapBin('String byte length exceeds the signed 32-bit range.')
    parts = bytearray()
    while length > 0x7F:
        parts.append((length & 0x7F) | 0x80)
        length >>= 7
    parts.append(length)
    return bytes(parts)


def _utf8(value: str) -> bytes:
    if not isinstance(value, str):
        raise BadMapBin('BinaryPacker names and text must be strings.')
    try:
        return value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise BadMapBin('Map text cannot be encoded as UTF-8.') from error


def _string(data: bytes) -> bytes:
    return _varlen(len(data)) + data


def child_count(count: int) -> bytes:
    if count > MAX_GAME_COUNT:
        raise BadMapBin(f'Map element has more than {MAX_GAME_COUNT} children.')
    return pack('<h', count)


def _rle(value: str, *, shorter_than: int) -> bytes | None:
    if not value or not value.isascii() and max(value) > '\xff':
        return None
    result = bytearray()
    limit = min(MAX_GAME_COUNT, shorter_than - 3)
    for char, run in groupby(value):
        count = sum(1 for _ in run)
        full, remainder = divmod(count, 255)
        length = 2 * (full + bool(remainder))
        if len(result) + length > limit:
            return None
        result.extend(bytes((255, ord(char))) * full)
        if remainder:
            result.extend((remainder, ord(char)))
    return pack('<Bh', ValueTag.RLE_STRING, len(result)) + result


class BinWriter:
    def __init__(self, lookup: Sequence[str] = ()) -> None:
        self._existing = len(lookup)
        self._indices = {value: i for i, value in enumerate(lookup)}
        self._table = bytearray()
        self._added = 0
        self._elements = 0
        self._data = bytearray()
        if self._existing > MAX_GAME_COUNT:
            raise BadMapBin('String table exceeds the game’s signed 16-bit count.')

    def index(self, value: str) -> bytes:
        i = self._indices.get(value)
        if i is None:
            i = self._existing + self._added
            if i >= MAX_GAME_COUNT:
                raise BadMapBin(f'Map string table exceeds {MAX_GAME_COUNT} entries.')
            self._table.extend(_string(_utf8(value)))
            self._indices[value] = i
            self._added += 1
        return pack('<h', i)

    def _value(self, value: AttrValue) -> bytes:
        if isinstance(value, str):
            if (i := self._indices.get(value)) is not None:
                return pack('<Bh', ValueTag.LOOKUP_STRING, i)
            text = _string(_utf8(value))
            compressed = _rle(value, shorter_than=len(text) + 1)
            return compressed if compressed is not None else bytes((ValueTag.STRING,)) + text
        if isinstance(value, bool):
            return pack('<B?', ValueTag.BOOLEAN, value)
        if isinstance(value, int):
            if 0 <= value <= 0xFF:
                return pack('<BB', ValueTag.BYTE, value)
            if -0x8000 <= value <= 0x7FFF:
                return pack('<Bh', ValueTag.SHORT, value)
            if -0x80000000 <= value <= 0x7FFFFFFF:
                return pack('<Bi', ValueTag.INT, value)
            raise BadMapBin(f'Map integer {value} is outside the signed 32-bit range.')
        if isinstance(value, float):
            try:
                return pack('<Bf', ValueTag.FLOAT, value)
            except OverflowError as error:
                raise BadMapBin(f'Map float {value} is outside the binary32 range.') from error
        raise BadMapBin(f'Unsupported map attribute type: {type(value).__name__}.')

    def append(self, data: bytes | memoryview) -> None:
        self._data.extend(data)

    def element(self, root: MapElement, *, depth: int, max_depth: int) -> None:
        pending = [iter((root,))]
        while pending:
            element = next(pending[-1], None)
            if element is None:
                pending.pop()
                continue
            if depth + len(pending) > max_depth:
                raise BadMapBin(f'Map element nesting exceeds {max_depth} levels.')
            self._elements += 1
            if self._elements > MAX_ELEMENT_COUNT:
                raise BadMapBin(f'Map element count exceeds {MAX_ELEMENT_COUNT}.')
            if len(element.attrs) > 0xFF:
                raise BadMapBin('Map element has more than 255 attributes.')
            self.append(self.index(element.name))
            self.append(bytes((len(element.attrs),)))
            for key, value in element.attrs.items():
                self.append(self.index(key))
                self.append(self._value(value))
            self.append(child_count(len(element.children)))
            pending.append(iter(element.children))

    def finish(self, package: str) -> bytes:
        return self.finish_with_header(_string(_utf8(BIN_HEADER)) + _string(_utf8(package)), b'')

    def finish_with_header(self, prefix: bytes, existing_table: bytes | memoryview) -> bytes:
        count = pack('<h', self._existing + self._added)
        return b''.join((prefix, count, existing_table, self._table, self._data))


def encode_map(map_data: MapData, *, max_depth: int | None) -> bytes:
    depth = depth_limit(max_depth)
    writer = BinWriter()
    writer.element(resolve_rooms(map_data.root, None, for_write=True), depth=0, max_depth=depth)
    data = writer.finish(map_data.package)
    BinReader(data, max_depth=depth).validate_map()
    return data
