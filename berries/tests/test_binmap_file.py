from collections.abc import MutableMapping
from dataclasses import replace
from io import BytesIO
from struct import pack
lazy from collections.abc import Buffer, Mapping
lazy from pathlib import Path

import pytest

from berries.game.map_data import MapData, MapElement
from berries.game.map_data.binary import (
    BadMapBin,
    BinMapFile,
    MapStringDecodeWarning,
    parse_map_meta,
)
lazy from berries.game.map_data import AttrValue


def _room(name: str, *children: MapElement) -> MapElement:
    return MapElement('level', {'name': name}, children)


def _map(*children: MapElement) -> MapData:
    return MapData('Sample', MapElement('Map', {}, children))


def _tree_content(root: MapElement) -> list[tuple[str, Mapping[str, AttrValue], int]]:
    return [(node.name, node.attrs, len(node.children)) for node in root.walk()]


def _assert_map_content(actual: MapData, expected: MapData) -> None:
    assert actual.package == expected.package
    assert _tree_content(actual.root) == _tree_content(expected.root)


@pytest.mark.parametrize(
    'data',
    [
        _map(),
        _map(
            MapElement('meta', {'unsetFlag': False}, (MapElement('mode', {'a': 0}, ()),)),
            MapElement(
                'levels',
                {},
                (
                    MapElement(
                        'level',
                        {
                            'byte': 255,
                            'short': -32768,
                            'large': 2147483647,
                            'floor': -2147483648,
                            'float': 1.25,
                            'floatZero': -0.0,
                            'text': '水晶',
                            'rle': '\xfc' * 511,
                            'lookup': 'level',
                        },
                        (_room('nested'),),
                    ),
                    _room('one'),
                ),
            ),
        ),
    ],
)
def test_complete_map_round_trip(data: MapData, tmp_path: Path) -> None:
    bin_data = data.to_bin()
    _assert_map_content(MapData.from_bin(bin_data), data)
    target = tmp_path / 'map.bin'
    data.write(target)
    _assert_map_content(MapData.read(target), data)
    sink = BytesIO(b'prefix')
    sink.seek(0, 2)
    data.write(sink)
    assert sink.getvalue() == b'prefix' + bin_data
    sink.seek(len(b'prefix'))
    _assert_map_content(MapData.read(sink), data)
    assert not sink.closed


def test_map_write_overwrites_existing_file(tmp_path: Path) -> None:
    target = tmp_path / 'map.bin'
    target.write_bytes(b'old contents' * 64)
    alias = tmp_path / 'same-file.bin'
    alias.hardlink_to(target)

    data = _map()
    data.write(target)
    assert alias.samefile(target)
    assert alias.read_bytes() == data.to_bin()


def test_map_write_accepts_short_write_without_retrying() -> None:
    class ShortStream(BytesIO):
        def write(self, data: Buffer, /) -> int:
            return super().write(memoryview(data)[:1])

    data = _map()
    target = ShortStream()
    data.write(target)
    assert target.getvalue() == data.to_bin()[:1]
    assert not target.closed


@pytest.mark.parametrize(
    ('root', 'message'),
    [
        (MapElement('Other', {}, ()), 'root element'),
        (MapElement('Map', {'bad': 2**31}, ()), 'signed 32-bit'),
        (MapElement('Map', {'bad': 1e100}, ()), 'binary32'),
        (MapElement('Map', {'bad': '\ud800'}, ()), 'UTF-8'),
        (MapElement('Map', {str(i): i for i in range(256)}, ()), '255 attributes'),
        (MapElement('Map', {}, (_room('child'),) * 32768), '32767 children'),
    ],
)
def test_invalid_full_map_leaves_output_untouched(
    root: MapElement, message: str, tmp_path: Path
) -> None:
    target = tmp_path / 'output.bin'
    target.write_bytes(b'original')
    with pytest.raises(BadMapBin, match=message):
        MapData('invalid', root).write(target)
    assert target.read_bytes() == b'original'


def test_complete_encoder_respects_iterative_depth_limit() -> None:
    node = MapElement('leaf', {}, ())
    for _ in range(1000):
        node = MapElement('node', {}, (node,))
    data = _map(node)
    with pytest.raises(BadMapBin, match='nesting exceeds'):
        data.to_bin()
    encoded = data.to_bin(max_depth=1002)
    assert len(tuple(MapData.from_bin(encoded, max_depth=1002).root.walk())) == 1002


def test_room_edits_preserve_keys_order_and_other_map_nodes(tmp_path: Path) -> None:
    unknown = MapElement('extension', {'a': 7}, ())
    other_levels = MapElement('levels', {}, (_room('untouched'),))
    original = _map(
        MapElement('meta', {'flag': False}, (MapElement('mode', {}, ()),)),
        MapElement(
            'levels',
            {'setting': True},
            (
                _room('bridge', MapElement('old', {}, ())),
                _room('neighbor', MapElement('kept', {}, ())),
                _room('obsolete'),
            ),
        ),
        other_levels,
        unknown,
    )
    path = tmp_path / 'map.bin'
    original.write(path)
    old_content = path.read_bytes()
    with BinMapFile.open(path) as file:
        meta = file.read_meta()
        assert meta is not None
        assert _tree_content(meta) == _tree_content(original.root.children[0])
        rooms = file.rooms
        first, second, obsolete = tuple(rooms)
        assert (first, second) == ('bridge', 'neighbor')
        assert dict(rooms[first].attrs) == {'name': 'bridge'}
        rooms[first] = replace(rooms[first], attrs={'name': first, 'new-field': '新值'})
        summit = rooms.insert_before(first, _room('summit'))
        rooms.move(second, before=summit)
        del rooms[obsolete]
        assert obsolete not in rooms
        assert tuple(rooms) == (second, summit, first)
        assert path.read_bytes() == old_content
        result = file.read()
        assert list(result.iter_rooms()) == list(rooms.values())
        assert result.root.children[1].attrs == {'setting': True}
        assert _tree_content(result.root.children[2]) == _tree_content(other_levels)
        assert result.root.children[3] == unknown
        file.write(path)
        assert tuple(rooms) == (second, summit, first)
    _assert_map_content(MapData.read(path), result)
    with pytest.raises(ValueError, match='closed'):
        rooms[first]


def test_mutable_mapping_inserts_missing_keys_at_end() -> None:
    source = _map(MapElement('levels', {}, (_room('first'),)))
    with BinMapFile.open(BytesIO(source.to_bin())) as file:
        rooms = file.rooms
        assert isinstance(rooms, MutableMapping)
        first = next(iter(rooms))
        second, third, fourth = 'second', 'third', 'fourth'
        rooms[second] = _room('second')
        updated = replace(_room('first'), attrs={'name': 'first', 'width': 320})
        rooms.update({first: updated, third: _room('third')})
        assert rooms.setdefault(first, _room('ignored')) == updated
        assert rooms.setdefault(fourth, _room('fourth')) == _room('fourth')
        assert tuple(rooms) == (first, second, third, fourth)
        assert rooms.pop(second) == _room('second')
        rooms[second] = _room('second')
        assert tuple(rooms) == (first, third, fourth, second)
        assert list(file.read().root.children[0].children) == list(rooms.values())


def test_rename_replaces_the_room_key_in_place_and_updates_the_bin() -> None:
    room = replace(
        _room('bridge', MapElement('entities', {}, ())),
        attrs={'name': 'bridge', 'width': 320},
    )
    source = _map(MapElement('levels', {}, (_room('start'), room, _room('summit'))))
    binary = source.to_bin()
    stream = BytesIO(binary)
    target = BytesIO()
    with BinMapFile.open(stream) as file:
        rooms = file.rooms
        iterator = iter(rooms)
        assert next(iterator) == 'start'
        rooms.rename('bridge', 'bridge')
        assert next(iterator) == 'bridge'
        with pytest.raises(KeyError, match='missing'):
            rooms.rename('missing', 'missing')
        with pytest.raises(BadMapBin, match="Duplicate room name: 'summit'"):
            rooms.rename('bridge', 'summit')
        assert list(iterator) == ['summit']
        file.write(target)
        assert target.getvalue() == binary

        iterator = iter(rooms)
        assert next(iterator) == 'start'
        rooms.rename('bridge', 'Bridge')
        with pytest.raises(RuntimeError, match='during iteration'):
            next(iterator)
        assert tuple(rooms) == ('start', 'Bridge', 'summit')
        assert 'bridge' not in rooms
        renamed = replace(room, attrs={'name': 'Bridge', 'width': 320})
        assert _tree_content(rooms['Bridge']) == _tree_content(renamed)
        expected = _map(MapElement('levels', {}, (_room('start'), renamed, _room('summit'))))
        _assert_map_content(file.read(), expected)
        target = BytesIO()
        file.write(target)
    assert stream.getvalue() == binary
    _assert_map_content(MapData.from_bin(target.getvalue()), expected)


@pytest.mark.parametrize('attrs', [{}, {'name': 42}])
def test_room_mapping_requires_a_string_name(attrs: dict[str, AttrValue]) -> None:
    invalid = MapElement('level', attrs, ())
    binary = _map(MapElement('levels', {}, (invalid,))).to_bin()
    with BinMapFile(binary) as file, pytest.raises(BadMapBin, match='Expected a string name'):
        _ = file.rooms
    with BinMapFile(_map().to_bin()) as file:
        with pytest.raises(BadMapBin, match='Expected a string name'):
            file.rooms['name'] = invalid
        assert not file.rooms


def test_room_order_keeps_iterators_valid_on_no_op_move() -> None:
    source = _map(MapElement('levels', {}, (_room('first'), _room('second'))))
    with BinMapFile.open(BytesIO(source.to_bin())) as file:
        rooms = file.rooms
        left, right = iter(rooms), iter(rooms)
        first = next(left)
        assert next(right) == first
        second = next(right)
        rooms.move(first, before=second)
        assert next(left) == second
        assert list(left) == list(right) == []
        _assert_map_content(file.read(), source)

        active = iter(rooms)
        assert next(active) == first
        rooms.move(first)
        with pytest.raises(RuntimeError, match='Room order changed'):
            next(active)
        assert list(file.read().root.children[0].children) == [
            _room('second'),
            _room('first'),
        ]

        rooms.clear()
        assert not file.read().root.children[0].children


def test_non_room_child_under_levels_is_rejected() -> None:
    levels = MapElement('levels', {}, (_room('first'),))
    source = _map(levels).to_bin().replace(b'\x05level', b'\x05extra')
    message = "Expected a level element under levels, got 'extra'"
    with pytest.raises(BadMapBin, match=message):
        MapData.from_bin(source)
    with BinMapFile.open(BytesIO(source)) as file:
        with pytest.raises(BadMapBin, match=message):
            _ = file.rooms
        target = BytesIO(b'untouched')
        with pytest.raises(BadMapBin, match=message):
            file.write(target)
        assert target.getvalue() == b'untouched'

    invalid = _map(replace(levels, children=[MapElement('extra', {}, ())]))
    with pytest.raises(BadMapBin, match=message):
        next(invalid.iter_rooms())
    with pytest.raises(BadMapBin, match=message):
        invalid.to_bin()


def _duplicate_rooms_bin() -> bytes:
    original = _map(
        MapElement(
            'levels',
            {},
            (
                _room('same', MapElement('one', {}, ())),
                _room('other'),
                _room('late', MapElement('two', {}, ())),
                _room('last', MapElement('three', {}, ())),
            ),
        ),
    )
    return (
        original.to_bin()
        .replace(b'\x06\x04late', b'\x06\x04same')
        .replace(b'\x06\x04last', b'\x06\x04same')
    )


def test_room_conflicts_default_to_the_first_record_on_read_and_write() -> None:
    source = _duplicate_rooms_bin()
    expected = [_room('same', MapElement('one', {}, ())), _room('other')]
    expected_contents = [_tree_content(room) for room in expected]
    decoded = MapData.from_bin(source)
    assert [_tree_content(room) for room in decoded.root.children[0].children] == expected_contents
    with BinMapFile.open(BytesIO(source)) as file:
        assert [_tree_content(room) for room in file.rooms.values()] == expected_contents
        _assert_map_content(file.read(), decoded)
        target = BytesIO()
        file.write(target)
    assert target.getvalue() != source
    _assert_map_content(MapData.from_bin(target.getvalue()), decoded)


def test_room_conflict_callback_merges_in_source_order_at_first_position() -> None:
    source = _duplicate_rooms_bin()
    calls: list[tuple[int, int]] = []

    def merge(old: MapElement, new: MapElement) -> MapElement:
        calls.append((len(old.children), len(new.children)))
        return replace(old, children=[*old.children, *new.children])

    expected = MapData.read(BytesIO(source), on_conflict=merge)
    first, second = tuple(expected.iter_rooms())
    assert [child.name for child in first.children] == ['one', 'two', 'three']
    assert second == _room('other')
    assert calls == [(1, 1), (2, 1)]
    calls.clear()

    with BinMapFile.open(BytesIO(source), on_conflict=merge) as file:
        assert not calls
        rooms = file.rooms
        assert calls == [(1, 1), (2, 1)]
        assert file.rooms is rooms
        key = next(iter(rooms))
        assert rooms[key] == first
        _assert_map_content(file.read(), expected)
        assert next(iter(file.rooms)) == key
        target = BytesIO()
        file.write(target)
    assert calls == [(1, 1), (2, 1)]
    _assert_map_content(MapData.from_bin(target.getvalue()), expected)


def test_room_conflicts_reject_invalid_results_and_edits() -> None:
    source = _duplicate_rooms_bin()
    with pytest.raises(BadMapBin, match="expected a level named 'same'"):
        MapData.from_bin(source, on_conflict=lambda _old, _new: _room('different'))
    with BinMapFile.open(
        BytesIO(source), on_conflict=lambda _old, _new: _room('different')
    ) as file:
        with pytest.raises(BadMapBin, match="expected a level named 'same'"):
            _ = file.rooms
        with pytest.raises(BadMapBin, match="expected a level named 'same'"):
            file.write(BytesIO())

    with BinMapFile.open(BytesIO(source)) as file:
        first, other = tuple(file.rooms)
        with pytest.raises(BadMapBin, match="Duplicate room name: 'same'"):
            file.rooms.insert_before(other, _room('same'))
        with pytest.raises(BadMapBin, match="Room key 'same' does not match its name 'other'"):
            file.rooms[first] = _room('other')
        assert tuple(file.rooms) == (first, other)
        assert first == 'same'
    with pytest.raises(BadMapBin, match="Duplicate room name: 'same'"):
        _map(MapElement('levels', {}, (_room('same'), _room('same')))).to_bin()


@pytest.mark.parametrize('empty_levels', [False, True])
def test_insert_into_map_without_rooms_and_clear_again(empty_levels: bool) -> None:
    original = _map(*(MapElement('levels', {}, ()) for _ in range(int(empty_levels))))
    with BinMapFile.open(BytesIO(original.to_bin())) as file:
        assert not file.rooms
        key = 'first'
        file.rooms[key] = _room('first')
        assert tuple(file.rooms) == (key,)
        assert list(file.read().iter_rooms()) == [_room('first')]
        file.rooms.clear()
        assert key not in file.rooms
        again = 'again'
        file.rooms[again] = _room('again')
        assert list(file.read().iter_rooms()) == [_room('again')]


def test_moving_an_unread_room_copies_its_original_bytes() -> None:
    raw_text = b'\xffreserve-this'
    tree = _map(
        MapElement(
            'levels',
            {},
            (
                _room('first'),
                _room('second', MapElement('entity', {'text': 'xreserve-this'}, ())),
            ),
        )
    )
    binary = tree.to_bin().replace(b'xreserve-this', raw_text)
    stream = BytesIO(binary)
    with BinMapFile.open(stream) as file:
        first, second = tuple(file.rooms)
        file.rooms.move(second, before=first)
        file.rooms.rename(first, 'updated')
        target = BytesIO()
        file.write(target)
        assert raw_text in target.getvalue()
        with pytest.warns(MapStringDecodeWarning, match='Invalid UTF-8'):
            restored = MapData.from_bin(target.getvalue())
        assert [room.attrs['name'] for room in restored.iter_rooms()] == ['second', 'updated']
    assert not stream.closed and stream.getvalue() == binary


def test_first_access_indexes_all_rooms_without_blocking_metadata_reads() -> None:
    meta = MapElement('meta', {'id': 'sample'}, ())
    binary = _map(meta, MapElement('levels', {}, (_room('first'), _room('second')))).to_bin()
    with BinMapFile.open(BytesIO(binary[:-1])) as file:
        assert file.read_meta() == meta
        for _ in range(2):
            with pytest.raises(BadMapBin, match='Unexpected end'):
                _ = file.rooms
        assert file.read_meta() == meta


def test_attribute_scans_reject_out_of_range_lookup_indices() -> None:
    header = b'\x0bCELESTE MAP\x06Sample\x02\x00\x03Map\x06target'
    invalid_name = header + pack('<HBHBHH', 0, 1, 2, 5, 0, 0)
    with pytest.raises(BadMapBin, match='String-table index out of range: 2'):
        parse_map_meta(invalid_name)

    invalid_value = header + pack('<HBHBHH', 0, 1, 1, 5, 2, 0)
    with (
        BinMapFile.open(BytesIO(invalid_value)) as file,
        pytest.raises(BadMapBin, match='String-table index out of range: 2'),
    ):
        file.write(BytesIO())


def test_writing_rejects_trailing_bytes_before_touching_target() -> None:
    binary = _map(MapElement('levels', {}, (_room('first'),))).to_bin() + b'tail'
    with BinMapFile.open(BytesIO(binary)) as file:
        key = next(iter(file.rooms))
        file.rooms.rename(key, 'changed')
        target = BytesIO(b'original')
        with pytest.raises(BadMapBin, match='trailing data'):
            file.write(target)
        assert target.getvalue() == b'original'


def test_unchanged_map_writes_identical_bytes() -> None:
    binary = _map().to_bin()
    # The legacy parser permits unsigned counts. BinaryPacker cannot read these.
    invalid_children = binary[:-2] + pack('<H', 0x8000)
    with BinMapFile.open(BytesIO(binary)) as file:
        result = BytesIO()
        file.write(result)
        assert result.getvalue() == binary
    with (
        BinMapFile.open(BytesIO(invalid_children)) as file,
        pytest.raises(BadMapBin, match='negative child count'),
    ):
        file.write(BytesIO())
