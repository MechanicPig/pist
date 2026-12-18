import asyncio
import json
from urllib.parse import urlsplit

import pytest
from aiohttp import ClientSession
from collex import CaseFoldDict

from berries.game.content import ContentPath
from berries.map_layout import MapEntrance, MapLayout, MapPreviewEntity, MapRespawn, MapRoom
from berries.map_preview import MapPreview
from test_support.browser import load_browser_modules
from test_support.map_factory import make_level_side
from test_support.preview import preview_request, preview_url


@pytest.mark.parametrize('seeded', (False, True))
def test_public_preview_observes_updates_to_supplied_dialog_mapping(seeded: bool) -> None:
    target, side = make_level_side(file_path='Maps/Pack/Target.bin')
    dialogs: dict[str, CaseFoldDict[str]] = {'en': CaseFoldDict()} if seeded else {}
    preview = MapPreview(
        ContentPath('Maps/Pack/Source.bin'),
        MapLayout((MapRoom('start', 0, 0, 32, 32),), (MapEntrance('start', target.sid),)),
        title='Source',
        dialogs=dialogs,
        routable_maps={target.sid: (target, side)},
    )
    dialogs['en'] = CaseFoldDict({target.dialog_key: 'Updated target'})
    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    state = asyncio.run(response.json())
    assert state['entrances'][0]['targetTitle'] == 'Updated target'


def test_public_preview_protocol_contains_only_objective_map_state() -> None:
    preview = MapPreview(
        ContentPath('Maps/Author/Pack/Map.bin'),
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
                    respawns=(MapRespawn(8, 16.5),),
                    entities=(
                        MapPreviewEntity(
                            8,
                            16,
                            'strawberry',
                            'strawberry.png',
                            key='start:1',
                            entity_name='strawberry',
                            attrs={'id': 1},
                        ),
                    ),
                ),
            ),
            (MapEntrance('start', 'Author/Pack/Target', 16, 24, 32, 24),),
        ),
        extra_entities={'start': (MapPreviewEntity(32, 48, 'audit'),)},
        title='Map',
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))

    assert asyncio.run(response.text()) is not None
    state = json.loads(asyncio.run(response.text()))
    assert state.keys() == {'title', 'rooms', 'entrances', 'canBack', 'canForward', 'canHome'}
    assert state['rooms'][0].keys() == {
        'name',
        'x',
        'y',
        'width',
        'height',
        'background',
        'solids',
        'entities',
        'respawns',
    }
    assert state['rooms'][0]['entities'] == [
        {
            'x': 8,
            'y': 16,
            'kind': 'strawberry',
            'key': 'start:1',
            'sprite': 'strawberry.png',
            'entityId': 'strawberry',
            'attrs': {'id': 1},
        },
        {'x': 32, 'y': 48, 'kind': 'audit'},
    ]
    assert state['rooms'][0]['respawns'] == [{'x': 8, 'y': 16.5}]


def test_public_preview_rejects_unavailable_map_entry() -> None:
    preview = MapPreview(
        ContentPath('Maps/Author/Pack/Map.bin'),
        MapLayout(
            (MapRoom('start', 0, 0, 320, 184),),
            (MapEntrance('start', 'Author/Pack/Target'),),
        ),
        title='Map',
    )

    response = asyncio.run(
        preview_request(preview, 'POST', 'open', {'targetSid': 'Author/Pack/Target'})
    )

    assert response.status == 400


def test_public_preview_serves_loopback_state_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preview = MapPreview(
        ContentPath('Maps/Test.bin'),
        MapLayout((MapRoom('room', 0, 0, 8, 8),)),
        title='Test',
    )
    urls: list[str] = []
    monkeypatch.setattr(
        'berries.map_preview.session.webbrowser.open', lambda url: urls.append(url) or True
    )

    async def check() -> None:
        task = asyncio.create_task(preview.preview())
        async with preview_url(task, urls) as url, ClientSession() as session:
            async with session.get(url) as response:
                page = await response.text()
                asset_dir = f'{urlsplit(url).path}/assets'
                assert f'{asset_dir}/map_preview.js' in page
            async with session.get(f'{url}/assets/canvas.js') as response:
                assert response.status == 200
                assert response.content_type == 'text/javascript'
                assert 'export class MapCanvas' in await response.text()
            async with session.get(f'{url}/state') as response:
                assert (await response.json())['rooms'][0]['name'] == 'room'
            modules = await load_browser_modules(session, url)
            assert {
                'canvas.js',
                'viewport.js',
                'geometry.js',
                'client.js',
                'object_info.js',
                'mouse.js',
            } <= modules
            async with session.get(f'{url}/assets/object_info.css') as response:
                assert response.status == 200
                assert response.content_type == 'text/css'
            for name in ('edit_state.js', 'room_list.js', 'index.html'):
                async with session.get(f'{url}/assets/{name}') as response:
                    assert response.status == 404
            async with session.post(f'{url}/close') as response:
                assert response.status == 200
            await task

    asyncio.run(check())
