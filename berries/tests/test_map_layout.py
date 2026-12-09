from pathlib import Path
from struct import pack

import pytest

from berries.entities.rules import EntityRules
from berries.game.content import ContentPath
from berries.game.map_data import MapData, MapElement
from berries.game.maps import ModMap, VanillaMap
from berries.map_entrances import MapEntranceSource, load_map_entrance_rules
from berries.map_layout import (
    MapEntrance,
    MapLayout,
    MapPreviewEntity,
)
from test_support.mod_factory import make_installed_mod


@pytest.mark.parametrize('source', ('zip', 'directory'))
@pytest.mark.parametrize('loader', ('active_map', 'path'))
def test_map_layout_reports_uninstalled_mod(tmp_path: Path, source: str, loader: str) -> None:
    mod_path = tmp_path / ('Removed.zip' if source == 'zip' else 'Removed')
    map_info = ContentPath('Maps/Removed/Map.bin')
    mod = make_installed_mod(
        source='zip' if source == 'zip' else 'directory',
        filename=mod_path.name,
        path=mod_path,
        metadata_name='Removed',
        metadata_version=None,
        maps=[map_info],
    )

    if loader == 'active_map':
        with pytest.raises(ValueError) as caught:
            MapLayout.from_map(ModMap(map_info, mod))
    else:
        with pytest.raises(ValueError) as caught:
            MapLayout.from_path(mod_path, map_info)

    assert mod_path.name in str(caught.value)
    if source == 'zip' and loader == 'active_map':
        assert isinstance(caught.value.__cause__, FileNotFoundError)


def _varlen(value: int) -> bytes:
    parts = bytearray()
    while value > 0x7F:
        parts.append(value % 0x80 + 0x80)
        value //= 0x80
    parts.append(value)
    return bytes(parts)


def _string(value: str) -> bytes:
    encoded = value.encode()
    return _varlen(len(encoded)) + encoded


def test_map_layout_exposes_runtime_room_names_without_replacing_raw_names(tmp_path: Path) -> None:
    tagged_name = 'lvl_first:cp:nsf'
    levels = MapElement('levels', {}, (MapElement('level', {'name': tagged_name}, ()),))
    map_data = MapData('Map', MapElement('Map', {}, (levels,)))
    path = ContentPath('Maps/Map.bin')
    map_path = tmp_path / path.as_posix()
    map_path.parent.mkdir()
    map_data.write(map_path)

    room = MapLayout.from_bin_map(map_data).rooms[0]
    vanilla_room = MapLayout.from_map(VanillaMap(path, tmp_path)).rooms[0]

    assert room.name == vanilla_room.name == tagged_name
    assert room.runtime_name == 'first'
    assert vanilla_room.runtime_name == 'first:cp:nsf'


def test_map_layout_keeps_rooms_without_complete_preview_bounds() -> None:
    map_data = MapData(
        package='Author/Pack/Map',
        root=MapElement(
            'Map',
            {},
            (
                MapElement(
                    'levels',
                    {},
                    (
                        MapElement(
                            'level',
                            {'name': 'start', 'x': 8, 'y': 16, 'width': 320, 'height': 184},
                            (),
                        ),
                        MapElement('level', {'name': 'secret'}, ()),
                    ),
                ),
            ),
        ),
    )

    layout = MapLayout.from_bin_map(map_data)

    assert layout.room_names == {'start', 'secret'}
    assert layout.rooms[0].has_bounds
    assert (
        layout.rooms[0].x,
        layout.rooms[0].y,
        layout.rooms[0].width,
        layout.rooms[0].height,
    ) == (
        8,
        16,
        320,
        184,
    )
    assert not layout.rooms[1].has_bounds


def test_map_layout_extracts_tiles_and_configured_entity_markers() -> None:
    map_data = MapData(
        package='Author/Pack/Map',
        root=MapElement(
            'Map',
            {},
            (
                MapElement(
                    'levels',
                    {},
                    (
                        MapElement(
                            'level',
                            {'name': 'start', 'x': 0, 'y': 0, 'width': 24, 'height': 16},
                            (
                                MapElement('bg', {'innerText': '010\n111'}, ()),
                                MapElement('solids', {'innerText': '100\n001'}, ()),
                                MapElement(
                                    'entities',
                                    {},
                                    (MapElement('strawberry', {'x': 8, 'y': 8}, ()),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    room = MapLayout.from_bin_map(map_data).rooms[0]

    assert room.background == ('010', '111')
    assert room.solids == ('100', '001')
    assert room.entities == (
        MapPreviewEntity(
            8,
            8,
            'strawberry',
            'strawberry.png',
            None,
            'strawberry',
            {'x': 8, 'y': 8},
        ),
    )


def test_map_layout_uses_rules_supplied_when_the_map_is_opened() -> None:
    map_data = MapData(
        package='Author/Pack/Map',
        root=MapElement(
            'Map',
            {},
            (
                MapElement(
                    'levels',
                    {},
                    (
                        MapElement(
                            'level',
                            {'name': 'start', 'x': 0, 'y': 0, 'width': 8, 'height': 8},
                            (
                                MapElement(
                                    'entities',
                                    {},
                                    (MapElement('Example/Seed', {'x': 4, 'y': 4}, ()),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    rules = EntityRules.model_validate(
        {
            'kinds': {'seed': {'label': 'Seed', 'sprite': 'seed.png'}},
            'entities': {'Example/Seed': {'rules': [{'kind': 'seed'}]}},
        }
    )

    room = MapLayout.from_bin_map(map_data, entity_rules=rules).rooms[0]

    assert room.entities == (
        MapPreviewEntity(
            4,
            4,
            'seed',
            'seed.png',
            None,
            'Example/Seed',
            {'x': 4, 'y': 4},
        ),
    )


def test_map_layout_extracts_collab_route_links() -> None:
    map_data = MapData(
        package='Author/Pack/Map',
        root=MapElement(
            'Map',
            {},
            (
                MapElement(
                    'levels',
                    {},
                    (
                        MapElement(
                            'level',
                            {'name': 'lobby'},
                            (
                                MapElement(
                                    'entities',
                                    {},
                                    (
                                        MapElement('strawberry', {'x': 8, 'y': 8}, ()),
                                        MapElement(
                                            'SJ2021/StrawberryJamJar',
                                            {'map': 'Author/Pack/SmallMap', 'x': 160, 'y': 40},
                                            (),
                                        ),
                                    ),
                                ),
                                MapElement(
                                    'triggers',
                                    {},
                                    (
                                        MapElement(
                                            'CollabUtils2/ChapterPanelTrigger',
                                            {
                                                'map': 'Author/Pack/Target',
                                                'x': 80,
                                                'y': 40,
                                                'width': 32,
                                                'height': 24,
                                            },
                                            (),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )

    assert MapLayout.from_bin_map(map_data).entrances == (
        MapEntrance(
            'lobby',
            'Author/Pack/SmallMap',
            136,
            8,
            48,
            32,
            MapEntranceSource.ENTITY,
            'SJ2021/StrawberryJamJar',
            {'map': 'Author/Pack/SmallMap', 'x': 160, 'y': 40},
        ),
        MapEntrance(
            'lobby',
            'Author/Pack/Target',
            80,
            40,
            32,
            24,
            MapEntranceSource.TRIGGER,
            'CollabUtils2/ChapterPanelTrigger',
            {
                'map': 'Author/Pack/Target',
                'x': 80,
                'y': 40,
                'width': 32,
                'height': 24,
            },
        ),
    )


def test_map_entrance_rules_allow_local_rule_overrides(tmp_path: Path) -> None:
    shared_path = tmp_path / 'shared.toml'
    shared_path.write_text(
        """[[rules]]
source = 'entity'
name = 'Test/Entrance'

[rules.region]
x = { attr = 'x' }
y = { attr = 'y' }
""",
        encoding='utf-8',
    )
    local_path = tmp_path / 'local.toml'
    local_path.write_text(
        """[[rules]]
source = 'entity'
name = 'Test/Entrance'

[rules.region]
x = { attr = 'x', offset = -8 }
y = { attr = 'y' }
width = { value = 16 }
height = { value = 16 }
""",
        encoding='utf-8',
    )

    rules = load_map_entrance_rules(shared_path).merged(load_map_entrance_rules(local_path))

    assert len(rules.rules) == 1
    rule = rules.rules[0]
    assert rule.region.x.resolve({'x': 24}) == 16
    assert rule.region.width is not None
    assert rule.region.width.resolve({}) == 16


def test_load_map_layout_reads_an_active_mod_map(tmp_path: Path) -> None:
    lookup = ('Map', 'levels', 'level', 'name')

    def element(name: str, attrs: list[bytes], children: list[bytes]) -> bytes:
        return b''.join(
            (
                pack('<H', lookup.index(name)),
                pack('<B', len(attrs)),
                *attrs,
                pack('<H', len(children)),
                *children,
            )
        )

    room_name = pack('<H', lookup.index('name')) + b'\x06' + _string('start')
    root = element('Map', [], [element('levels', [], [element('level', [room_name], [])])])
    data = b''.join((_string('CELESTE MAP'), _string('Author/Pack/Map'), pack('<H', len(lookup))))
    data += b''.join(map(_string, lookup)) + root + b'trailing payload'
    mod_dir = tmp_path / 'Mod'
    map_path = mod_dir / 'Maps' / 'Author' / 'Pack' / 'Map.bin'
    map_path.parent.mkdir(parents=True)
    map_path.write_bytes(data)
    mod = make_installed_mod(
        source='directory',
        filename='Mod',
        path=str(mod_dir),
        metadata_name='Mod',
        metadata_version=None,
    )

    layout = MapLayout.from_map(ModMap(ContentPath('Maps/Author/Pack/Map.bin'), mod))

    assert [room.name for room in layout.rooms] == ['start']
