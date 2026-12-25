"""Read-only loopback browser preview for Celeste maps."""

from dataclasses import dataclass
lazy from collections.abc import Callable, Mapping

from aiohttp import web
from pydantic import BaseModel, Field

from berries.game.maps import Map
lazy from berries import map_layout
lazy from berries.entities.rules import EntityRules
lazy from berries.game.content import ContentPath
lazy from berries.game.levels import LevelRef
lazy from berries.game.localizer import LocalizedDialogs
lazy from berries.game.map_data.binary import (
    MapStringDecodeWarning,
)
lazy from berries.map_entrances import MapEntranceRules

from .navigation import OpenMapReq, PreviewNavigation
from .responses import PreviewEntityResp, PreviewRoomResp
from .session import PreviewAssets, PreviewSession
lazy from .navigation import EntranceResp

_RoomResp = PreviewRoomResp[PreviewEntityResp]


class _StateResp(BaseModel, frozen=True, extra='forbid'):
    title: str
    rooms: tuple[_RoomResp, ...]
    entrances: tuple[EntranceResp, ...]
    can_back: bool = Field(serialization_alias='canBack')
    can_forward: bool = Field(serialization_alias='canForward')
    can_home: bool = Field(serialization_alias='canHome')


@dataclass(eq=False)
class _PreviewPage:
    map_file: ContentPath
    title: str
    layout: map_layout.MapLayout


class MapPreview:
    """Serve a read-only loopback preview, borrowing the supplied Dialog mapping."""

    def __init__(
        self,
        map_source: ContentPath | Map,
        layout: map_layout.MapLayout,
        *,
        title: str,
        dialogs: LocalizedDialogs | None = None,
        routable_maps: Mapping[str, LevelRef] | None = None,
        extra_entities: Mapping[str, tuple[map_layout.MapPreviewEntity, ...]] | None = None,
        on_map_warning: Callable[[Map, MapStringDecodeWarning], None] | None = None,
        entity_rules: EntityRules | None = None,
        entrance_rules: MapEntranceRules | None = None,
    ) -> None:
        map_file = map_source.file_path if isinstance(map_source, Map) else map_source
        self._navigation = PreviewNavigation(
            _PreviewPage(map_file, title, layout),
            dialogs={} if dialogs is None else dialogs,
            maps=routable_maps,
            on_map_warning=on_map_warning,
            entity_rules=entity_rules,
            entrance_rules=entrance_rules,
        )
        self._extra_entities = {} if extra_entities is None else dict(extra_entities)
        self._session = PreviewSession(PreviewAssets('berries.map_preview'))

    async def preview(self) -> None:
        """Open the browser preview and wait until its page is closed."""
        base = self._session.base_path
        await self._session.run(
            (
                web.get(f'{base}/state', self._state),
                web.post(f'{base}/open', self._open),
                web.post(f'{base}/back', self._back),
                web.post(f'{base}/forward', self._forward),
                web.post(f'{base}/home', self._home),
                web.post(f'{base}/close', self._close),
            )
        )

    async def _state(self, _: web.Request) -> web.Response:
        return self._state_response()

    def _state_response(self) -> web.Response:
        return web.json_response(self._state_data().model_dump(by_alias=True, exclude_none=True))

    def _state_data(self) -> _StateResp:
        page = self._navigation.current
        return _StateResp(
            title=page.title,
            rooms=tuple(self._room_resp(room) for room in page.layout.rooms),
            entrances=self._navigation.entrances(page.layout),
            can_back=self._navigation.can_back,
            can_forward=self._navigation.can_forward,
            can_home=self._navigation.can_back,
        )

    def _room_resp(self, room: map_layout.MapRoom) -> _RoomResp:
        entities = (*room.entities, *self._extra_entities.get(room.name, ()))
        return _RoomResp(
            name=room.name,
            x=room.x,
            y=room.y,
            width=room.width,
            height=room.height,
            background=room.background,
            solids=room.solids,
            entities=tuple(PreviewEntityResp.from_entity(entity) for entity in entities),
            respawns=room.respawns,
        )

    async def _open(self, req: web.Request) -> web.Response:
        try:
            target_sid = OpenMapReq.model_validate(await req.json()).target_sid
        except ValueError, web.HTTPException:
            return web.json_response({'error': '无效的目标地图。'}, status=400)
        page = self._navigation.current
        try:
            target_level, target_side, layout = await self._navigation.load_target(
                page.layout, target_sid
            )
        except ValueError as error:
            return web.json_response({'error': str(error)}, status=400)
        if self._navigation.current is not page:
            return self._state_response()
        target = target_level[target_side]
        self._navigation.append(
            _PreviewPage(
                target.file_path,
                self._navigation.localizer.level_name(target_level, fallback=True),
                layout,
            )
        )
        return self._state_response()

    async def _back(self, _: web.Request) -> web.Response:
        if not self._navigation.back():
            return web.json_response({'error': '没有可后退的地图。'}, status=400)
        return self._state_response()

    async def _forward(self, _: web.Request) -> web.Response:
        if not self._navigation.forward():
            return web.json_response({'error': '没有可前进的地图。'}, status=400)
        return self._state_response()

    async def _home(self, _: web.Request) -> web.Response:
        self._navigation.home()
        return self._state_response()

    async def _close(self, _: web.Request) -> web.Response:
        self._session.close()
        return web.json_response({'ok': True})
