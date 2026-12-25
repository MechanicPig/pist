import asyncio
import json
from fractions import Fraction
from threading import Barrier
from typing import cast
from urllib.parse import urlsplit
lazy from pathlib import Path

import pytest
from aiohttp import ClientSession
from collex import CaseFoldDict
lazy from aiohttp import ClientResponse

from berries.entities.config import (
    load_default_entity_rules,
)
from berries.game.content import ContentPath
from berries.game.duration import Duration
from berries.game.levels import Level, LevelSide
from berries.game.map_data import MapData, MapElement
from berries.game.maps import ModMap, VanillaMap
from berries.game.mods import LocalMod
from berries.game.saves.rooms import RoomStats
from berries.map_entrances import MapEntranceSource
from berries.map_layout import MapEntrance, MapLayout, MapPreviewEntity, MapRespawn, MapRoom
from berries.map_preview.session import PreviewAssets
from pist.entity_stats import EntityStatRules, load_entity_stat_rules, map_entity_stats
from pist.map_preview import MapPreview, MapPreviewMode
from pist.routes.models import MapRoute
from pist.routes.store import RouteStore
from test_support.browser import load_browser_modules
from test_support.map_factory import make_level_side
from test_support.preview import preview_client, preview_request, preview_url
from test_support.saves import make_first_clear_lookup
lazy from berries.entities.rules import EntityRules
lazy from berries.game.levels import MapKey
lazy from berries.game.map_data import MapDecodeObserver
lazy from berries.game.maps import Map
lazy from berries.map_entrances import MapEntranceRules


@pytest.mark.parametrize('seeded', (False, True))
def test_preview_observes_updates_to_supplied_dialog_and_audit_mappings(seeded: bool) -> None:
    target, side = make_level_side(file_path='Maps/Pack/Target.bin')
    dialogs: dict[str, CaseFoldDict[str]] = {'en': CaseFoldDict()} if seeded else {}
    entities: dict[str, tuple[MapPreviewEntity, ...]] = {'other': ()} if seeded else {}
    preview = MapPreview(
        ContentPath('Maps/Pack/Source.bin'),
        MapLayout((MapRoom('start', 0, 0, 32, 32),), (MapEntrance('start', target.sid),)),
        title='Source',
        dialogs=dialogs,
        audit_entities=entities,
        routable_maps={target.sid: (target, side)},
    )
    dialogs['en'] = CaseFoldDict({target.dialog_key: 'Updated target'})
    entities['start'] = (MapPreviewEntity(8, 8, 'audit'),)
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    state = asyncio.run(response.json())
    assert state['entrances'][0]['targetTitle'] == 'Updated target'
    assert state['rooms'][0]['entities'][0]['kind'] == 'audit'


@pytest.mark.parametrize(
    ('translation', 'expected'),
    [(None, '{Ascensia_manyMaps_theOutskirts_welcome}'), ('', '')],
)
def test_chapter_panel_trigger_preserves_an_explicitly_empty_title(
    translation: str | None, expected: str
) -> None:
    target, side = make_level_side(file_path='Maps/Ascensia/manyMaps/theOutskirts/welcome.bin')
    entrance = MapEntrance(
        's-3f',
        target.sid,
        source=MapEntranceSource.TRIGGER,
        element_name='CollabUtils2/ChapterPanelTrigger',
        attrs={'map': target.sid},
    )
    preview = MapPreview(
        ContentPath('Maps/0-Lobby/TempleTrials.bin'),
        MapLayout((MapRoom('s-3f', 0, 0, 320, 184),), (entrance,)),
        title='TempleTrials',
        dialogs={
            'en': CaseFoldDict({} if translation is None else {target.dialog_key: translation})
        },
        routable_maps={target.sid: (target, side)},
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    state = asyncio.run(response.json())

    assert state['entrances'][0]['targetTitle'] == expected
    assert state['entrances'][0]['available'] is True


@pytest.mark.parametrize('ambiguous', [False, True])
@pytest.mark.parametrize(
    ('map_name', 'stored_name', 'other_name'),
    [
        ('lvl_middle: subtitle', 'middle', 'middle'),
        ('middle\r\n', 'middle\n', 'middle\n'),
        ('middle\r\n', 'middle\r\n', 'middle\n'),
    ],
)
def test_first_clear_matches_runtime_room_names(
    ambiguous: bool, map_name: str, stored_name: str, other_name: str
) -> None:
    map_file = ContentPath('Maps/Pack/Map.bin')
    rooms = [
        MapRoom('start', 0, 0, 32, 32),
        MapRoom(map_name, 32, 0, 32, 32),
        MapRoom('goal', 64, 0, 32, 32),
    ]
    if ambiguous:
        rooms.append(MapRoom(other_name, 32, 32, 32, 32))
    order = ('start', stored_name, 'goal')
    duration = Duration.from_dotnet_ticks(10_000_000)
    preview = MapPreview(
        map_file,
        MapLayout(tuple(rooms)),
        title='Map',
        first_clear_rooms=order,
        first_clear_lookup=make_first_clear_lookup(
            {'Pack/Map': order},
            {'Pack/Map': {stored_name: 0}},
            {'Pack/Map': dict.fromkeys(order, duration)},
        ),
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    state = asyncio.run(response.json())
    assert state['rooms'][1]['name'] == map_name
    assert state['rooms'][2]['firstClearTime'] == '00:01'
    if ambiguous:
        assert state['firstClearRooms'] == ['start', None, 'goal']
        assert state['selected'] == ['goal', 'start']
        assert 'firstClearDeath' not in state['rooms'][1]
        assert 'firstClearTime' not in state['rooms'][3]
        assert 'firstClearCumulativeTime' not in state['rooms'][2]
    else:
        assert state['firstClearRooms'] == ['start', map_name, 'goal']
        assert map_name in state['selected']
        assert state['rooms'][1]['firstClearDeath'] == 0
        assert state['rooms'][1]['firstClearTime'] == '00:01'
        assert state['rooms'][2]['firstClearCumulativeTime'] == '00:03'


@pytest.mark.parametrize(
    ('stem', 'keys'),
    [
        ('01B-Map', [('Pack/01A-Map', LevelSide.B)]),
        ('1X-Map', [('Pack/1-Map', LevelSide.C)]),
        ('Map-B', [('Pack/Map', LevelSide.B)]),
        ('Map-B', [('Pack/Map-B', LevelSide.A)]),
        ('Map-B', [('Pack/Map-B', LevelSide.A), ('Pack/Map', LevelSide.B)]),
        ('1B-Map', [('Pack/1-Map', LevelSide.B), ('Pack/1A-Map', LevelSide.B)]),
    ],
)
def test_path_only_preview_uses_only_unambiguous_first_clear_data(
    stem: str, keys: list[MapKey]
) -> None:
    def lookup(sid: str, side: LevelSide) -> RoomStats | None:
        return RoomStats(room_deaths={'room': 7}) if (sid, side) in keys else None

    preview = MapPreview(
        ContentPath(f'Maps/Pack/{stem}.bin'),
        MapLayout((MapRoom('room', 0, 0, 32, 32),)),
        title='Map',
        first_clear_lookup=lookup,
    )
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    room = asyncio.run(response.json())['rooms'][0]
    assert room.get('firstClearDeath') == (7 if len(keys) == 1 else None)


def test_preview_with_level_uses_only_the_assembled_identity() -> None:
    mod = LocalMod('Pack.zip')
    maps = tuple(
        ModMap(ContentPath(f'Maps/Pack/{stem}.bin'), mod) for stem in ('01-Map-A', '1B-Map')
    )
    level = Level('Pack/01-Map-A', maps)
    queried: list[MapKey] = []

    def lookup(sid: str, side: LevelSide) -> RoomStats | None:
        queried.append((sid, side))
        return None

    MapPreview(
        level[LevelSide.B],
        MapLayout(()),
        title='Map',
        level_side=(level, LevelSide.B),
        first_clear_lookup=lookup,
    )
    assert queried == [('Pack/01-Map-A', LevelSide.B)]


def test_first_clear_lookup_is_cached_and_failed_navigation_keeps_current_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = VanillaMap(ContentPath('Maps/Pack/Target.bin'), tmp_path)
    level = Level('Pack/Target', (target,))
    queried: list[MapKey] = []

    def lookup(sid: str, side: LevelSide) -> RoomStats | None:
        queried.append((sid, side))
        if sid == level.sid:
            raise ValueError('Invalid target first-clear record')
        return None

    preview = MapPreview(
        ContentPath('Maps/Pack/Source.bin'),
        MapLayout((MapRoom('source', 0, 0, 8, 8),), (MapEntrance('source', level.sid),)),
        title='Source',
        first_clear_lookup=lookup,
        routable_maps={level.sid: (level, LevelSide.A)},
    )
    assert queried == [('Pack/Source', LevelSide.A)]
    monkeypatch.setattr(
        'berries.map_preview.navigation.map_layout.MapLayout.from_map',
        lambda _, **kwargs: MapLayout((MapRoom('target', 0, 0, 8, 8),)),
    )
    before = asyncio.run(preview_request(preview, 'GET', 'state'))
    response = asyncio.run(preview_request(preview, 'POST', 'open', {'targetSid': level.sid}))
    assert response.status == 400 and asyncio.run(response.text()) is not None
    assert 'Invalid target' in asyncio.run(response.text())
    after = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(before.json()) == asyncio.run(after.json())
    assert queried == [('Pack/Source', LevelSide.A), (level.sid, LevelSide.A)]


@pytest.mark.parametrize('failure', ['connect', 'query', 'payload'])
def test_route_read_failure_keeps_current_page_history_and_saved_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    store = RouteStore(tmp_path / 'routes.sqlite3')
    source = ContentPath('Maps/Pack/Source.bin')
    target, side = make_level_side(file_path='Maps/Pack/Target.bin')
    saved = MapRoute(map_file=source.as_posix(), rooms=('source',), room_counts={'source': 2})
    store.save(saved)
    preview = MapPreview(
        source,
        MapLayout((MapRoom('source', 0, 0, 8, 8),), (MapEntrance('source', target.sid),)),
        title='Source',
        route_store=store,
        saved_route=saved,
        routable_maps={target.sid: (target, side)},
    )
    monkeypatch.setattr(
        MapLayout, 'from_map', lambda *_args, **_kwargs: MapLayout((MapRoom('target', 0, 0, 8, 8),))
    )

    async def check() -> None:
        async with preview_client(preview) as (client, url):
            payload = {'targetSid': target.sid}
            async with client.post(f'{url}/open', json=payload) as opened:
                assert opened.status == 200
                forward = await opened.json()
            async with client.post(f'{url}/back') as back:
                before = await back.json()
                assert before['canForward'] and before['selected'] == ['source']
            if failure == 'connect':
                store.path = tmp_path
            elif failure == 'query':
                store.path = tmp_path / 'empty.sqlite3'
            else:
                with store.connect() as conn:
                    conn.execute(
                        'INSERT INTO map_routes (map_file, updated_at, payload) VALUES (?, ?, ?)',
                        (target[side].file_path.as_posix(), '2026-12-12', '{}'),
                    )
            async with client.post(f'{url}/open', json=payload) as failed:
                assert failed.status == 500
                assert failed.content_type == 'application/json'
                assert target[side].file_path.as_posix() in (await failed.json())['error']
            async with client.get(f'{url}/state') as current:
                assert await current.json() == before
            async with client.post(f'{url}/cancel') as cancelled:
                assert await cancelled.json() == before
            async with client.post(f'{url}/forward') as restored:
                assert await restored.json() == forward

    asyncio.run(check())
    assert RouteStore(tmp_path / 'routes.sqlite3').load(saved.map_file) == saved


def test_failed_route_save_returns_json_and_preserves_cancel_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    map_info = ContentPath('Maps/Test.bin')
    store = RouteStore(tmp_path / 'routes.sqlite3')
    original = MapRoute(map_file=map_info.as_posix(), rooms=('start',), room_counts={'start': 2})
    store.save(original)
    layout = MapLayout((MapRoom('start', 0, 0, 100, 100), MapRoom('goal', 100, 0, 100, 100)))
    saved_routes: list[MapRoute] = []
    preview = MapPreview(
        map_info,
        layout,
        title='Map',
        route_store=store,
        saved_route=original,
        on_route_saved=saved_routes.append,
    )
    urls: list[str] = []
    monkeypatch.setattr(
        'berries.map_preview.session.webbrowser.open', lambda url: urls.append(url) or True
    )
    with store.connect() as conn:
        conn.execute(
            """CREATE TRIGGER reject_route BEFORE INSERT ON map_routes BEGIN
            SELECT RAISE(ABORT, 'simulated route write failure'); END"""
        )

    async def run() -> None:
        task = asyncio.create_task(preview.preview())
        async with preview_url(task, urls) as url, ClientSession() as session:
            payload = {'rooms': ['goal'], 'roomCounts': {'goal': 3}}
            async with session.post(f'{url}/save', json=payload) as response:
                assert response.status == 500
                assert 'simulated route write failure' in (await response.json())['error']
            async with session.post(f'{url}/cancel') as response:
                state = await response.json()
                assert state['selected'] == ['start']
                assert state['rooms'][0]['roomCount'] == 2
            assert store.load(original.map_file) == original
            assert saved_routes == []
            reopened = MapPreview(
                map_info,
                layout,
                title='Map',
                route_store=store,
                saved_route=store.load(original.map_file),
            )
            state_response = await preview_request(reopened, 'GET', 'state')
            assert (await state_response.text()) is not None
            assert json.loads(await state_response.text())['selected'] == ['start']
            with store.connect() as conn:
                conn.execute('DROP TRIGGER reject_route')
            async with session.post(f'{url}/save', json=payload) as response:
                assert response.status == 200
            async with session.post(f'{url}/cancel') as response:
                state = await response.json()
                assert state['selected'] == ['goal']
                assert state['rooms'][1]['roomCount'] == 3
            assert store.load(original.map_file) == MapRoute(
                map_file=original.map_file, rooms=('goal',), room_counts={'goal': 3}
            )
            assert saved_routes == [store.load(original.map_file)]

    asyncio.run(run())


def test_map_preview_rejects_invalid_browser_requests() -> None:
    preview = MapPreview(
        ContentPath('Maps/Test.bin'),
        MapLayout((MapRoom('room', 0, 0, 8, 8),)),
        title='Test',
    )

    async def check() -> tuple[ClientResponse, ClientResponse]:
        return (
            await preview_request(preview, 'POST', 'open', {'targetSid': 1}),
            await preview_request(
                preview, 'POST', 'save', {'rooms': ['room'], 'roomCounts': {'room': True}}
            ),
        )

    open_response, save_response = asyncio.run(check())

    assert open_response.status == 400
    assert save_response.status == 400


def test_map_preview_state_includes_tiles_markers_and_initial_selection() -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    preview = MapPreview(
        map_info,
        MapLayout(
            (
                MapRoom(
                    'start',
                    0,
                    0,
                    320,
                    184,
                    background=('10',),
                    solids=('01',),
                    entities=(MapPreviewEntity(8, 16, 'strawberry'),),
                    respawns=(),
                ),
                MapRoom('goal', 400, 0, 320, 184),
            ),
            (MapEntrance('start', 'Author/Pack/Target', 16, 24, 32, 24),),
        ),
        first_clear_rooms=('start', 'goal'),
        saved_route=MapRoute(map_file=map_info.as_posix(), rooms=('start',)),
        first_clear_lookup=make_first_clear_lookup(
            {},
            {'Author/Pack/Map': {'start': 2}},
            {
                'Author/Pack/Map': {
                    'start': Duration.from_dotnet_ticks(2550 * 10000),
                    'goal': Duration.from_dotnet_ticks(1450 * 10000),
                }
            },
        ),
        title='Map',
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.text()) is not None
    state = json.loads(asyncio.run(response.text()))

    assert state['title'] == 'Map'
    assert state['initialMode'] == 'edit_route'
    assert state['selected'] == ['start']
    assert state['firstClearRooms'] == ['start', 'goal']
    assert state['rooms'][0]['firstClearDeath'] == 2
    assert state['rooms'][0]['firstClearTime'] == '00:02'
    assert state['rooms'][0]['firstClearCumulativeTime'] == '00:02'
    assert state['rooms'][1]['firstClearTime'] == '00:01'
    assert state['rooms'][1]['firstClearCumulativeTime'] == '00:04'
    assert state['rooms'][0]['respawnCount'] == 0
    assert state['rooms'][0]['roomCount'] == 1
    assert state['rooms'][0]['background'] == ['10']
    assert state['rooms'][0]['entities'] == [{'x': 8, 'y': 16, 'kind': 'strawberry'}]
    assert state['rooms'][0]['respawns'] == []
    assert state['entrances'][0]['x'] == 16
    assert state['entrances'][0]['y'] == 24
    assert state['entrances'][0]['width'] == 32
    assert state['entrances'][0]['height'] == 24


@pytest.mark.parametrize(
    'first,second,first_text,second_text,cumulative_text',
    (
        (0, 0, '00:00', '00:00', '00:00'),
        (9_999_999, 1, '00:00', '00:00', '00:01'),
        (2**60, -1, '32025597:21:00', '-00:00', '32025597:21:00'),
        (-10_000_001, 2, '-00:01', '00:00', '-00:00'),
        (35_999_999_999, 1, '59:59', '00:00', '1:00:00'),
    ),
)
def test_map_preview_accumulates_exact_ticks_before_display(
    first: int, second: int, first_text: str, second_text: str, cumulative_text: str
) -> None:
    preview = MapPreview(
        ContentPath('Maps/Test.bin'),
        MapLayout((MapRoom('a', 0, 0, 320, 184), MapRoom('b', 400, 0, 320, 184))),
        title='Test',
        first_clear_rooms=('a', 'b'),
        first_clear_lookup=make_first_clear_lookup(
            {},
            {},
            {
                'Test': {
                    'a': Duration.from_dotnet_ticks(first),
                    'b': Duration.from_dotnet_ticks(second),
                }
            },
        ),
    )
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.text()) is not None
    rooms = json.loads(asyncio.run(response.text()))['rooms']
    assert rooms[0]['firstClearTime'] == first_text
    assert rooms[1]['firstClearTime'] == second_text
    assert rooms[1]['firstClearCumulativeTime'] == cumulative_text
    assert all('firstClearTimeTicks' not in room for room in rooms)
    assert all('firstClearCumulativeTimeTicks' not in room for room in rooms)


def test_map_preview_preserves_duration_without_tick_conversion() -> None:
    duration = Duration(Fraction(1, 3))
    preview = MapPreview(
        ContentPath('Maps/Test.bin'),
        MapLayout(tuple(MapRoom(name, i * 400, 0, 320, 184) for i, name in enumerate('abc'))),
        title='Test',
        first_clear_rooms=('a', 'b', 'c'),
        first_clear_lookup=make_first_clear_lookup(
            {}, {}, {'Test': dict.fromkeys('abc', duration)}
        ),
    )
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    rooms = asyncio.run(response.json())['rooms']
    assert [room['firstClearTime'] for room in rooms] == ['00:00'] * 3
    assert [room['firstClearCumulativeTime'] for room in rooms] == ['00:00', '00:00', '00:01']


def test_map_preview_serializes_public_respawn_positions() -> None:
    preview = MapPreview(
        ContentPath('Maps/Test.bin'),
        MapLayout((MapRoom('a', 0, 0, 320, 184, respawns=(MapRespawn(8, 16.5),)),)),
        title='Test',
    )
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.text()) is not None
    room = json.loads(asyncio.run(response.text()))['rooms'][0]
    assert room['respawns'] == [{'x': 8, 'y': 16.5}]
    assert room['respawnCount'] == 1


def test_map_preview_cumulative_time_stops_after_a_missing_room_time() -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    preview = MapPreview(
        map_info,
        MapLayout(
            (
                MapRoom('start', 0, 0, 320, 184),
                MapRoom('middle', 400, 0, 320, 184),
                MapRoom('goal', 800, 0, 320, 184),
            )
        ),
        title='Map',
        first_clear_rooms=('start', 'middle', 'goal'),
        first_clear_lookup=make_first_clear_lookup(
            {},
            {},
            {
                'Author/Pack/Map': {
                    'start': Duration.from_dotnet_ticks(1000 * 10000),
                    'goal': Duration.from_dotnet_ticks(3000 * 10000),
                }
            },
        ),
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.text()) is not None
    rooms = json.loads(asyncio.run(response.text()))['rooms']

    assert rooms[0]['firstClearCumulativeTime'] == '00:01'
    assert 'firstClearCumulativeTime' not in rooms[1]
    assert 'firstClearCumulativeTime' not in rooms[2]
    assert 'firstClearTime' not in rooms[1]
    assert rooms[2]['firstClearTime'] == '00:03'


def test_map_preview_state_exposes_configured_marker_sprite() -> None:
    map_info = ContentPath('Maps/Test.bin')
    preview = MapPreview(
        map_info,
        MapLayout(
            (
                MapRoom(
                    'room',
                    0,
                    0,
                    8,
                    8,
                    entities=(
                        MapPreviewEntity(
                            4,
                            4,
                            'seed',
                            'seed.png',
                            entity_name='Example/Seed',
                            attrs={'x': 4, 'y': 4, 'color': 'blue'},
                        ),
                    ),
                ),
            )
        ),
        title='Map',
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.text()) is not None

    assert json.loads(asyncio.run(response.text()))['rooms'][0]['entities'] == [
        {
            'x': 4,
            'y': 4,
            'kind': 'seed',
            'sprite': 'seed.png',
            'entityId': 'Example/Seed',
            'attrs': {'x': 4, 'y': 4, 'color': 'blue'},
        }
    ]


def test_map_preview_persists_entity_exclusions_with_the_route(tmp_path: Path) -> None:
    map_info = ContentPath('Maps/Test.bin')
    local_data = RouteStore(tmp_path / 'local-data.sqlite3')
    preview = MapPreview(
        map_info,
        MapLayout(
            (MapRoom('room', 0, 0, 8, 8, entities=(MapPreviewEntity(4, 4, 'seed', key='seed'),)),)
        ),
        title='Map',
        saved_route=MapRoute(
            map_file=map_info.as_posix(),
            rooms=(),
            excluded_entities=frozenset({'seed'}),
        ),
        route_store=local_data,
    )

    async def check() -> object:
        state = await preview_request(preview, 'GET', 'state')
        await preview_request(
            preview, 'POST', 'save', {'rooms': ['room'], 'excludedEntities': ['seed']}
        )
        assert (await state.text()) is not None
        data = cast(dict[str, list[dict[str, object]]], json.loads(await state.text()))
        assert (await state.json())['excludedEntities'] == ['seed']
        return data['rooms'][0]['entities']

    entities = asyncio.run(check())
    route = local_data.load(map_info.as_posix())

    assert entities == [{'x': 4, 'y': 4, 'kind': 'seed', 'key': 'seed'}]
    assert route is not None
    assert route.excluded_entities == frozenset({'seed'})


def test_map_preview_state_exposes_collectible_summary_inputs() -> None:
    map_info = ContentPath('Maps/Test.bin')
    classification_rules = load_default_entity_rules()
    preview = MapPreview(
        map_info,
        MapLayout(
            (
                MapRoom(
                    'room',
                    0,
                    0,
                    8,
                    8,
                    entities=(
                        MapPreviewEntity(
                            2,
                            2,
                            'end_level_heart',
                            key='end',
                        ),
                        MapPreviewEntity(
                            6,
                            6,
                            'keep_going_heart',
                            key='extra',
                        ),
                    ),
                ),
            )
        ),
        title='Map',
        saved_route=MapRoute(
            map_file=map_info.as_posix(),
            rooms=(),
            excluded_entities=frozenset({'extra'}),
        ),
        classification_rules=classification_rules,
        statistic_rules=load_entity_stat_rules(classification_rules),
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))

    state = asyncio.run(response.json())
    assert state['statistics'] == [
        {
            'aggregation': 'select',
            'label': '水晶之心',
            'absentValue': '无',
            'entries': [{'key': 'end', 'value': '通关收集'}, {'key': 'extra', 'value': '额外收集'}],
        }
    ]
    assert state['excludedEntities'] == ['extra']


def test_preview_statistics_include_unplaced_and_unkeyed_entities_for_each_rule() -> None:
    rules = load_default_entity_rules()
    berry = load_entity_stat_rules(rules).stats['strawberry']
    stats = EntityStatRules(
        stats={'strawberry': berry, 'also': berry.model_copy(update={'field': '其他统计'})}
    )
    entities = MapElement(
        'entities',
        {},
        (
            MapElement('strawberry', {'x': 8, 'y': 8}, ()),
            MapElement('strawberry', {'id': 2}, ()),
            MapElement('unknown', {'id': 3}, ()),
        ),
    )
    room = MapElement('level', {'name': 'start'}, (entities,))
    data = MapData('Pack/Map', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    layout = MapLayout.from_bin_map(data, entity_rules=rules)
    route = MapRoute(
        map_file='Maps/Pack/Map.bin',
        rooms=('start', 'removed'),
        room_counts={'removed': 3},
        excluded_entities=frozenset({'start:2', 'removed:1'}),
    )
    preview = MapPreview(
        ContentPath(route.map_file),
        layout,
        title='Map',
        saved_route=route,
        classification_rules=rules,
        statistic_rules=stats,
    )
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    state = asyncio.run(response.json())
    assert len(state['rooms'][0]['entities']) == 1
    assert state['selected'] == ['start']
    assert state['missingRooms'] == ['removed']
    assert state['missingExclusions'] == ['removed:1']
    assert state['excludedEntities'] == ['start:2']
    assert route.for_rooms(layout.room_names).room_count == 1
    assert route.room_count == 4
    expected = map_entity_stats(data, entity_rules=rules, stat_rules=stats)
    assert expected.counts == {'strawberry': 2, 'also': 2}
    assert [s['entries'] for s in state['statistics']] == [[{}, {'key': 'start:2'}]] * 2
    saved = asyncio.run(
        preview_request(
            preview, 'POST', 'save', {'rooms': ['start'], 'excludedEntities': ['start:2']}
        )
    )
    assert saved.status == 200
    refreshed = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert (asyncio.run(refreshed.json()))['missingRooms'] == []


def test_read_only_map_preview_marks_audited_entities_without_exposing_routes() -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    preview = MapPreview(
        map_info,
        MapLayout(
            (MapRoom('start', 0, 0, 320, 184, entities=(MapPreviewEntity(8, 16, 'strawberry'),)),),
            (MapEntrance('start', 'Author/Pack/Target', 16, 24, 32, 24),),
        ),
        title='Map',
        audit_entities={'start': (MapPreviewEntity(32, 48, 'audit'),)},
        read_only=True,
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.text()) is not None
    state = json.loads(asyncio.run(response.text()))

    assert state['readOnly'] is True
    assert state['initialMode'] == 'preview'
    assert state['entrances'] == []
    assert state['rooms'][0]['entities'] == [
        {'x': 8, 'y': 16, 'kind': 'strawberry'},
        {'x': 32, 'y': 48, 'kind': 'audit'},
    ]

    async def check() -> int:
        response = await preview_request(preview, 'POST', 'save', {'rooms': ['start']})
        return response.status

    assert asyncio.run(check()) == 400


def test_preview_mode_exposes_routes_and_can_save_edits() -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    preview = MapPreview(
        map_info,
        MapLayout(
            (MapRoom('start', 0, 0, 320, 184),),
            (
                MapEntrance(
                    'start',
                    'Author/Pack/Target',
                    x=16,
                    y=24,
                    width=32,
                    height=24,
                    source=MapEntranceSource.TRIGGER,
                    element_name='CollabUtils2/ChapterPanelTrigger',
                    attrs={'map': 'Author/Pack/Target'},
                ),
            ),
        ),
        title='Map',
        initial_mode=MapPreviewMode.PREVIEW,
    )

    async def check() -> tuple[dict[str, object], int]:
        state_response = await preview_request(preview, 'GET', 'state')
        assert (await state_response.text()) is not None
        save_response = await preview_request(preview, 'POST', 'save', {'rooms': ['start']})
        return json.loads(await state_response.text()), save_response.status

    state, save_status = asyncio.run(check())

    assert state['readOnly'] is False
    assert state['initialMode'] == 'preview'
    assert state['entrances'] == [
        {
            'room': 'start',
            'targetSid': 'Author/Pack/Target',
            'x': 16,
            'y': 24,
            'width': 32,
            'height': 24,
            'targetTitle': 'Author/Pack/Target',
            'available': False,
            'source': 'trigger',
            'entityId': 'CollabUtils2/ChapterPanelTrigger',
            'attrs': {'map': 'Author/Pack/Target'},
        }
    ]
    assert save_status == 200


def test_map_preview_save_validates_rooms_and_persists_layout_order(tmp_path: Path) -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    local_data = RouteStore(tmp_path / 'local-data.sqlite3')
    preview = MapPreview(
        map_info,
        MapLayout((MapRoom('start', 0, 0, 320, 184), MapRoom('goal', 400, 0, 320, 184))),
        title='Map',
        route_store=local_data,
    )

    async def check() -> int:
        invalid = await preview_request(preview, 'POST', 'save', {'rooms': ['missing']})
        await preview_request(preview, 'POST', 'save', {'rooms': ['goal', 'start']})
        return invalid.status

    status = asyncio.run(check())
    route = local_data.load(map_info.as_posix())

    assert status == 400
    assert route is not None
    assert route == MapRoute(map_file=map_info.as_posix(), rooms=('start', 'goal'))


def test_map_preview_saves_explicit_in_game_room_counts(tmp_path: Path) -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    local_data = RouteStore(tmp_path / 'local-data.sqlite3')
    preview = MapPreview(
        map_info,
        MapLayout((MapRoom('start', 0, 0, 320, 184), MapRoom('goal', 400, 0, 320, 184))),
        title='Map',
        route_store=local_data,
    )

    async def check() -> None:
        await preview_request(
            preview,
            'POST',
            'save',
            {'rooms': ['goal', 'start'], 'roomCounts': {'start': 2, 'goal': 1}},
        )

    asyncio.run(check())
    route = local_data.load(map_info.as_posix())

    assert route is not None
    assert route == MapRoute(
        map_file=map_info.as_posix(),
        rooms=('start', 'goal'),
        room_counts={'start': 2},
    )
    assert route.room_count == 3


def test_map_preview_rejects_non_positive_explicit_room_count(tmp_path: Path) -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    preview = MapPreview(
        map_info,
        MapLayout((MapRoom('start', 0, 0, 320, 184),)),
        title='Map',
        route_store=RouteStore(tmp_path / 'local-data.sqlite3'),
    )

    async def check() -> int:
        response = await preview_request(
            preview, 'POST', 'save', {'rooms': ['start'], 'roomCounts': {'start': 0}}
        )
        return response.status

    assert asyncio.run(check()) == 400


def test_map_preview_serves_packaged_game_assets() -> None:
    preview = MapPreview(ContentPath('Maps/Author/Pack/Map.bin'), MapLayout(()), title='Map')
    response = asyncio.run(preview_request(preview, 'GET', 'game-assets/strawberry.png'))

    assert response.content_type == 'image/png'


def test_map_preview_serves_any_existing_safe_packaged_sprite() -> None:
    assert PreviewAssets('pist.map_preview').sprite('silverberry.png') is not None


def test_map_preview_serves_only_safe_local_configured_sprites(tmp_path: Path) -> None:
    sprites = tmp_path / 'sprites'
    sprites.mkdir()
    (sprites / 'seed.png').write_bytes(b'png')
    assets = PreviewAssets('pist.map_preview', sprite_dir=sprites)

    assert assets.sprite('seed.png') == b'png'
    assert assets.sprite('../seed.png') is None


def test_map_preview_opens_only_a_linked_map_and_keeps_page_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ContentPath('Maps/Author/Pack/Source.bin')
    target = ContentPath('Maps/Author/Pack/Target.bin')
    source_mod = LocalMod('SourceMod')
    target_mod = LocalMod('TargetMod')
    local_data = RouteStore(tmp_path / 'local-data.sqlite3')
    local_data.save(MapRoute(map_file=target.as_posix(), rooms=('saved',)))
    preview = MapPreview(
        ModMap(source, source_mod),
        MapLayout(
            (MapRoom('lobby', 0, 0, 320, 184),), (MapEntrance('lobby', 'Author/Pack/Target'),)
        ),
        title='Source',
        route_store=local_data,
        first_clear_lookup=make_first_clear_lookup({'Author/Pack/Target': ('target',)}),
        dialogs={
            'en': CaseFoldDict(
                {
                    'Author_Pack_Source': 'Source',
                    'Author_Pack_Target': 'Target',
                }
            ),
            'ja': CaseFoldDict({'Author_Pack_Target': 'ターゲット'}),
        },
        lang='ja',
        routable_maps={
            'Author/Pack/Target': (
                Level(
                    sid='Author/Pack/Target',
                    maps=(ModMap(target, target_mod),),
                ),
                LevelSide.A,
            )
        },
    )
    loaded_targets: list[Map] = []
    decoding = Barrier(2, timeout=5)

    def load_target(
        loaded_map: Map,
        *,
        entity_rules: EntityRules | None = None,
        entrance_rules: MapEntranceRules | None = None,
        observe_decode: MapDecodeObserver | None = None,
    ) -> MapLayout:
        loaded_targets.append(loaded_map)
        decoding.wait()
        return MapLayout((MapRoom('target:cp', 0, 0, 320, 184), MapRoom('saved', 400, 0, 320, 184)))

    monkeypatch.setattr(
        'berries.map_preview.navigation.map_layout.MapLayout.from_map',
        load_target,
    )

    async def check() -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
        async with preview_client(preview) as (client, url):
            async with client.get(f'{url}/state') as response:
                state = await response.json()
            assert state['entrances'][0]['targetTitle'] == 'ターゲット'
            first_open, second_open = await asyncio.gather(
                client.post(f'{url}/open', json={'targetSid': 'Author/Pack/Target'}),
                client.post(f'{url}/open', json={'targetSid': 'Author/Pack/Target'}),
            )
            assert first_open.status == second_open.status == 200
            async with client.post(f'{url}/back') as backed:
                back_state = await backed.json()
            async with client.post(f'{url}/forward') as forwarded:
                forward_state = await forwarded.json()
            return await first_open.json(), back_state, forward_state

    opened, backed, forwarded = asyncio.run(check())

    assert opened['title'] == 'ターゲット'
    assert opened['selected'] == ['saved']
    assert opened['firstClearRooms'] == ['target:cp']
    assert opened['canBack'] is True
    assert opened['canForward'] is False
    assert backed['title'] == 'Source'
    assert backed['canBack'] is False
    assert backed['canForward'] is True
    assert forwarded['title'] == 'ターゲット'
    assert loaded_targets
    assert all(
        isinstance(loaded_target, ModMap) and loaded_target.mod is target_mod
        for loaded_target in loaded_targets
    )


def test_map_preview_uses_runtime_level_key_for_linked_isolated_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = ContentPath('Maps/Author/Pack/Source.bin')
    target = ContentPath('Maps/Author/Pack/Target-B.bin')
    source_mod = LocalMod('SourceMod')
    target_mod = LocalMod('TargetMod')
    target_level = Level(
        sid='Author/Pack/Target-B',
        maps=(ModMap(target, target_mod),),
    )
    preview = MapPreview(
        ModMap(source, source_mod),
        MapLayout(
            (MapRoom('lobby', 0, 0, 320, 184),),
            (MapEntrance('lobby', target_level.sid),),
        ),
        title='Source',
        first_clear_lookup=make_first_clear_lookup(
            {target_level.sid: ('target',)},
            {target_level.sid: {'target': 4}},
            {target_level.sid: {'target': Duration.from_dotnet_ticks(2500 * 10000)}},
        ),
        dialogs={'en': CaseFoldDict({'Author_Pack_Target_B': 'Isolated Side'})},
        routable_maps={target_level.sid: (target_level, LevelSide.A)},
    )
    monkeypatch.setattr(
        'berries.map_preview.navigation.map_layout.MapLayout.from_map',
        lambda _, **_rules: MapLayout((MapRoom('target', 0, 0, 320, 184),)),
    )

    response = asyncio.run(
        preview_request(preview, 'POST', 'open', {'targetSid': target_level.sid})
    )

    assert asyncio.run(response.text()) is not None
    opened = json.loads(asyncio.run(response.text()))
    assert opened['title'] == 'Isolated Side'
    assert opened['selected'] == ['target']
    assert opened['firstClearRooms'] == ['target']
    assert opened['rooms'][0]['firstClearDeath'] == 4
    assert opened['rooms'][0]['firstClearTime'] == '00:02'


def test_map_preview_serves_loopback_state_and_persists_saved_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    map_info = ContentPath('Maps/Author/Pack/Map.bin')
    local_data = RouteStore(tmp_path / 'local-data.sqlite3')
    preview = MapPreview(
        map_info,
        MapLayout((MapRoom('start', 0, 0, 320, 184), MapRoom('goal', 400, 0, 320, 184))),
        title='Map',
        route_store=local_data,
    )
    urls: list[str] = []
    monkeypatch.setattr(
        'berries.map_preview.session.webbrowser.open', lambda url: urls.append(url) or True
    )

    async def check() -> MapRoute | None:
        task = asyncio.create_task(preview.preview())
        async with preview_url(task, urls) as url, ClientSession() as session:
            async with session.get(url) as response:
                page = await response.text()
                asset_dir = f'{urlsplit(url).path}/assets'
                assert f'{asset_dir}/map_preview.css' in page
                assert f'{asset_dir}/map_preview.js' in page
                assert 'name="mode" value="edit_route"' in page
            async with session.get(f'{url}/assets/canvas.js') as response:
                assert response.status == 200
                assert response.content_type == 'text/javascript'
                assert 'export class MapCanvas' in await response.text()
            async with session.get(f'{url}/state') as response:
                state = await response.json()
                assert state['rooms'][1]['name'] == 'goal'
                assert state['initialMode'] == 'edit_route'
            async with session.get(f'{url}/assets/map_preview.js') as response:
                assert response.content_type == 'text/javascript'
                assert await response.text()
            modules = await load_browser_modules(session, url)
            assert {
                'viewport.js',
                'geometry.js',
                'client.js',
                'edit_state.js',
                'overlays.js',
                'object_info.js',
                'mouse.js',
                'room_list.js',
            } <= modules
            async with session.get(f'{url}/assets/unregistered.js') as response:
                assert response.status == 404
            async with session.get(f'{url}/assets/object_info.css') as response:
                assert response.status == 200
                assert response.content_type == 'text/css'
            async with session.post(f'{url}/save', json={'rooms': ['goal']}) as response:
                assert response.status == 200
            async with session.post(f'{url}/abandon') as response:
                assert response.status == 200
            return await task

    assert asyncio.run(check()) is None
    assert local_data.load(map_info.as_posix()) == MapRoute(
        map_file=map_info.as_posix(), rooms=('goal',)
    )
