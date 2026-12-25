from contextlib import nullcontext
from dataclasses import replace
from struct import pack
from zipfile import ZipFile
lazy from pathlib import Path
lazy from typing import Literal

import pytest

from berries.game import collab, map_data
from berries.game.content import ContentPath
from berries.game.map_data import MapData, MapElement
from berries.game.map_data.binary import (
    BadMapBin,
)
from berries.game.maps import ModMap, VanillaMap
from berries.game.mods import LocalMod
lazy from berries.game.maps import Map


def test_transform_map_edits_members_and_rebuilds_only_changed_ancestors() -> None:
    node = MapElement('node', {'x': 1, 'helperField': 'preserved'}, ())
    entity = MapElement('helper/entity', {'id': 1}, (node,))
    removed = MapElement('helper/remove', {'id': 2}, ())
    trigger = MapElement('helper/trigger', {'id': 3}, ())
    room = MapElement(
        'level',
        {'name': 'start'},
        (MapElement('entities', {}, (entity, removed)), MapElement('triggers', {}, ())),
    )
    untouched = MapElement('level', {'name': 'end'}, ())
    levels = MapElement('levels', {}, (room, untouched))
    data = MapData('test', MapElement('Map', {}, (levels,)))
    visited: list[str] = []

    def edit(element: MapElement, parents: tuple[MapElement, ...]) -> MapElement | None:
        visited.append(element.name)
        if element is node:
            assert parents[-2] is room.children[0]
            assert parents[-1] is entity
            return replace(element, attrs={**element.attrs, 'x': 10})
        if element is removed:
            return None
        if element.name == 'triggers':
            return replace(element, children=(*element.children, trigger))
        if element.name == 'entities':
            assert len(element.children) == 1
        return element

    result = data.transform(edit)
    assert visited == [
        'node',
        'helper/entity',
        'helper/remove',
        'entities',
        'triggers',
        'level',
        'level',
        'levels',
        'Map',
    ]
    assert tuple(result.iter_rooms())[1] is untouched
    assert room.children[0].children == (entity, removed)
    assert node.attrs['x'] == 1
    edited_room = next(MapData.from_bin(result.to_bin()).iter_rooms())
    entities, triggers = edited_room.children
    (edited_entity,) = entities.children
    assert edited_entity.children[0].attrs == {'x': 10, 'helperField': 'preserved'}
    assert [item.name for item in triggers.children] == ['helper/trigger']


def test_transform_map_root_and_noop() -> None:
    root = MapElement('Map', {}, (MapElement('levels', {}, ()),))
    data = MapData('test', root)
    assert data.transform(lambda element, _: element) is data
    assert root.transform(lambda *_: None) is None
    with pytest.raises(ValueError, match='root'):
        data.transform(lambda *_: None)


def _map_source(tmp_path: Path, source: Literal['zip', 'directory', 'game'], data: bytes) -> Map:
    file_path = ContentPath('Maps/Example.bin')
    if source == 'zip':
        path = tmp_path / 'Example.zip'
        with ZipFile(path, 'w') as archive:
            archive.writestr(file_path.as_posix(), data)
    else:
        path = tmp_path / 'Content'
        target = path / file_path.as_posix()
        target.parent.mkdir(parents=True)
        target.write_bytes(data)
    if source == 'game':
        return VanillaMap(file_path, path)
    return ModMap(file_path, LocalMod(path))


def _source_path(map_file: Map) -> Path:
    if isinstance(map_file, VanillaMap):
        return map_file.content_dir
    assert isinstance(map_file, ModMap)
    return map_file.mod.path


@pytest.mark.parametrize('source', ('zip', 'directory', 'game'))
def test_map_data_reads_sources_and_allows_trailing_payload(
    tmp_path: Path, source: Literal['zip', 'directory', 'game']
) -> None:
    data = b'\x0bCELESTE MAP\x07Example' + pack('<H', 1) + b'\x03Map'
    data += pack('<HBH', 0, 0, 0) + b'trailing payload'
    loaded_map = _map_source(tmp_path, source, data)

    with loaded_map.open_root() as root:
        assert (root / loaded_map.file_path).is_file()
    with loaded_map.open() as file:
        assert file.read(1) == data[:1]
        file.seek(0)
        streamed = MapData.read(file, allow_trailing=True)
        assert not file.closed
    assert file.closed

    active = map_data.load_map_data(loaded_map)
    isolated = map_data.load_map_data_from_path(_source_path(loaded_map), loaded_map.file_path)

    assert active == isolated == streamed
    assert active.package == 'Example'
    assert active.root.name == 'Map'
    assert collab.JournalRefs.from_map(loaded_map).campaign_refs == ()
    if source == 'zip':
        _source_path(loaded_map).unlink()


@pytest.mark.parametrize('source', ('zip', 'directory', 'game'))
def test_map_data_preserves_invalid_bin_diagnostics(
    tmp_path: Path, source: Literal['zip', 'directory', 'game']
) -> None:
    data = b'not a map'
    loaded_map = _map_source(tmp_path, source, data)
    sizes: list[int] = []

    def observe(size: int) -> nullcontext[None]:
        sizes.append(size)
        return nullcontext()

    with pytest.raises(BadMapBin):
        map_data.load_map_data(loaded_map, observe_decode=observe)
    assert sizes == [len(data)]
    with pytest.raises(BadMapBin):
        map_data.load_map_data_from_path(_source_path(loaded_map), loaded_map.file_path)


def test_collab_reports_removed_archive(tmp_path: Path) -> None:
    loaded_map = _map_source(tmp_path, 'zip', b'map')
    _source_path(loaded_map).unlink()
    with pytest.raises(ValueError) as caught:
        collab.JournalRefs.from_map(loaded_map)
    assert isinstance(caught.value.__cause__, FileNotFoundError)
    assert _source_path(loaded_map).name in str(caught.value)


@pytest.mark.parametrize('source', ('zip', 'directory'))
@pytest.mark.parametrize('is_directory', (False, True))
def test_map_data_reports_unreadable_entry(
    tmp_path: Path, source: Literal['zip', 'directory'], is_directory: bool
) -> None:
    loaded_map = _map_source(tmp_path, source, b'map')
    assert isinstance(loaded_map, ModMap)
    missing = ModMap(ContentPath('Maps/Missing.bin'), loaded_map.mod)
    if is_directory:
        if source == 'zip':
            with ZipFile(missing.mod.path, 'a') as archive:
                archive.writestr(f'{missing.file_path.as_posix()}/', b'')
        else:
            (missing.mod.path / missing.file_path).mkdir()

    with missing.open_root() as root:
        assert not (root / missing.file_path).is_file()
    with pytest.raises(ValueError) as open_error, missing.open():
        pytest.fail('Opened an unreadable map file')
    assert 'Maps/Missing.bin' in str(open_error.value)
    assert isinstance(open_error.value.__cause__, OSError)
    for load in (
        lambda: map_data.load_map_data(missing),
        lambda: map_data.load_map_data_from_path(missing.mod.path, missing.file_path),
    ):
        with pytest.raises(ValueError) as caught:
            load()
        assert 'Maps/Missing.bin' in str(caught.value)
        error_type = OSError
        if source == 'zip':
            error_type = IsADirectoryError if is_directory else FileNotFoundError
        assert isinstance(caught.value.__cause__, error_type)


@pytest.mark.parametrize('source', ('directory', 'zip'))
@pytest.mark.parametrize('name', ('../outside.bin', '/absolute.bin', 'Maps//A.bin', 'C:map.bin'))
def test_map_path_rejects_invalid_virtual_names(
    tmp_path: Path, source: Literal['directory', 'zip'], name: str
) -> None:
    loaded = _map_source(tmp_path, source, b'map')
    with pytest.raises(ValueError, match='Content paths must'):
        map_data.load_map_data_from_path(_source_path(loaded), name)
