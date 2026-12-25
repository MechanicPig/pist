"""Map lookups and raw inspection across local directories and Mod ZIPs."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from berries.cli import main
from berries.game.map_data import MapData, MapElement

pytestmark = pytest.mark.usefixtures('isolated_cli')


def _map(*, extra: bool = False) -> bytes:
    entities = [
        MapElement(
            'spinner',
            {'id': 4, 'x': 17, 'y': 14, 'frost': True},
            (
                MapElement('node', {'x': 18, 'y': 15}, ()),
                MapElement('node', {'x': 40, 'y': 10}, ()),
            ),
        ),
        MapElement('jumpThru', {'id': 6, 'x': 20, 'y': 0}, ()),
        MapElement('jumpThru', {'id': 7, 'texture': ''}, ()),
        MapElement('jumpThru', {'id': 8, 'texture': 'wood'}, ()),
        MapElement('player', {'id': 9, 'x': 8, 'y': 32}, ()),
    ]
    if extra:
        entities.append(MapElement('spinner', {'id': 5, 'x': 24, 'y': 22}, ()))
    trigger = MapElement('VanillaHelper/Lua', {'id': 4, 'x': 16, 'y': 11}, ())
    room = MapElement(
        'level',
        {'name': 'lvl_Fork:tag', 'x': -450, 'y': 2552, 'width': 320, 'height': 184},
        (
            MapElement('entities', {}, entities),
            MapElement('triggers', {}, (trigger,)),
            MapElement('solids', {'innerText': '0a10b\n00022'}, ()),
        ),
    )
    root = MapElement(
        'Map', {}, (MapElement('meta', {'Dreaming': True}, ()), MapElement('levels', {}, (room,)))
    )
    return MapData('Example', root).to_bin()


@pytest.fixture
def mod_path(tmp_path: Path) -> Path:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    archive = mods / 'Sample.zip'
    with ZipFile(archive, 'w') as z:
        z.writestr('everest.yaml', '- Name: Helper\n- Name: Example\n')
        z.writestr('Maps/Test/Map.bin', _map())
        z.writestr('Maps/Test/Map.meta.yaml', 'Dreaming: false\n')
        z.writestr('Maps/Test/Map-B.bin', _map(extra=True))
        z.writestr('Dialog/English.txt', 'Test_Map=Staircase\nTest=Lobby\n')
        z.writestr('Dialog/Simplified Chinese.txt', 'Test_Map=楼梯\nTest=大厅\n')
    return archive


def test_search_and_query_side_by_sid(
    mod_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(['config', 'set', '-g', str(tmp_path), '--lang', 'zh-cn']) == 0
    capsys.readouterr()
    for term in ('staircase', '楼梯', 'Test/Map', '大厅', 'Sample.zip', 'Helper'):
        assert main(['maps', 'list', term, '--json']) == 0
        a, b = json.loads(capsys.readouterr().out)
        assert (a['side'], b['side']) == ('A', 'B')
        assert a['source'] == str(mod_path) and b['map'] == 'Maps/Test/Map-B.bin'
        assert a['modules'] == ['Helper', 'Example']
        assert a['name'] == a['name_zh'] == '楼梯' and a['name_en'] == 'Staircase'
        assert a['campaign_name'] == '大厅' and a['sid'] == 'Test/Map'
    assert main(['maps', 'list', '--lang', 'en', '--side', 'A', '--json']) == 0
    assert json.loads(capsys.readouterr().out)[0]['name'] == 'Staircase'
    args = ['maps', 'entities', '--sid', 'Test/Map', '-n', 'spinner', '--json']
    assert main(args) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1
    assert main([*args, '--side', 'B']) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2
    assert main([*args, '--side', 'C']) == 2


def test_zip_rooms_entities_attributes_and_metadata(
    mod_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = [str(mod_path), '--map', 'Maps/*/Map.bin', '--json']
    assert main(['maps', 'rooms', *args, '-r', 'Fork', '--attrs']) == 0
    (room,) = json.loads(capsys.readouterr().out)
    assert room['room'] == 'lvl_Fork:tag' and room['attrs']['width'] == 320
    assert (
        main(
            [
                'maps',
                'entities',
                *args,
                '-r',
                'lvl_Fork:tag',
                '--attr',
                'id',
                '4',
                '--attr',
                'frost',
                'true',
                '--bounds',
                '-433',
                '2566',
                '1',
                '1',
            ]
        )
        == 0
    )
    (item,) = json.loads(capsys.readouterr().out)
    assert item['id'] == 4 and item['name'] == 'spinner'
    assert item['attrs']['x'] == 17 and item['attrs']['frost'] is True
    assert (item['world_x'], item['world_y']) == (-433, 2566)
    assert item['nodes'] == [{'x': 18, 'y': 15}, {'x': 40, 'y': 10}]
    assert (
        main(['maps', 'entities', *args, '--group', 'triggers', '--contains', 'VanillaHelper/'])
        == 0
    )
    (trigger,) = json.loads(capsys.readouterr().out)
    assert trigger['name'] == 'VanillaHelper/Lua' and trigger['group'] == 'triggers'
    assert main(['maps', 'meta', *args]) == 0
    (meta,) = json.loads(capsys.readouterr().out)
    assert meta['package'] == 'Example' and meta['meta']['Dreaming'] is True
    assert meta['sidecar'] == 'Dreaming: false\n'


def test_world_point_and_tile_spans_use_game_bounds(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / 'city.bin'
    path.write_bytes(_map())
    args = [str(path), '--json', '-r', 'Fork']
    assert main(['maps', 'rooms', *args, '--at', '-450', '2552']) == 0
    (room,) = json.loads(capsys.readouterr().out)
    assert room['bounds'] == [-450, 2552, -130, 2732]
    assert room['spawns'] == [[-442, 2584]]
    assert room['runtime_name'] == 'Fork'
    assert room['entity_count'] == 5 and room['trigger_count'] == 1
    assert main(['maps', 'rooms', *args, '--at', '-450', '2732']) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main(['maps', 'solids', *args, '--bounds', '-438', '2551', '22', '9']) == 0
    (span,) = json.loads(capsys.readouterr().out)
    assert [span[key] for key in ('left', 'top', 'right', 'bottom')] == [-440, 2552, -424, 2560]


def test_count_multiple_inputs_preserves_missing_and_empty_values(
    tmp_path: Path, mod_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    loose = tmp_path / 'chapter'
    loose.mkdir()
    (loose / 'Level.bin').write_bytes(_map())
    assert (
        main(
            [
                'maps',
                'entities',
                str(loose),
                str(mod_path),
                '-n',
                'jumpThru',
                '--by-attr',
                'texture',
                '--json',
            ]
        )
        == 0
    )
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 9
    assert {r['map'] for r in rows} == {'Level.bin', 'Maps/Test/Map.bin', 'Maps/Test/Map-B.bin'}
    assert all(r['count'] == 1 for r in rows)
    assert [r['value'] for r in rows[:3]] == [None, '', 'wood']
    assert main(['maps', 'entities', str(mod_path), '--count', '-n', 'spinner', '--json']) == 0
    assert sorted(r['count'] for r in json.loads(capsys.readouterr().out)) == [1, 2]


@pytest.mark.parametrize(
    'args',
    [
        ['list', '--side', 'none'],
        ['rooms', '--sid', 'Test/Map', '--side', 'NULL'],
        ['entities', '--sid', 'Test/Map', '--group', 'null'],
        ['rooms', '--sid', 'Test/Map', '--at', '-130.4', '2552'],
        ['entities', '--sid', 'Test/Map', '--bounds', '2.5', '0', '1', '1'],
        ['solids', '--sid', 'Test/Map', '--bounds', '-450', '2552', '8', '1.5'],
    ],
)
def test_invalid_filters_are_rejected_before_querying(
    args: list[str], mod_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as error:
        main(['maps', *args, '-g', str(mod_path.parent.parent), '--json'])
    assert error.value.code == 2
    output = capsys.readouterr()
    assert not output.out and output.err


def test_invalid_map_selections_produce_no_partial_json(
    tmp_path: Path, mod_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / 'bad.bin'
    bad.write_bytes(b'not a map')
    for args in (
        [],
        [str(mod_path), '--sid', 'Test/Map'],
        ['--sid', 'Test/Map'],
        [str(mod_path), '--side', 'A'],
        [str(mod_path), '--map', 'missing.bin'],
        [str(mod_path), '--bounds', '0', '0', '20', '0'],
        [str(mod_path), str(bad)],
    ):
        assert main(['maps', 'entities', *args, '--json']) == 2
        output = capsys.readouterr()
        assert not output.out and output.err
    assert str(bad) in output.err
