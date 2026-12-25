"""Personal map preview with route editing and first-clear overlays."""

import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
lazy from collections.abc import Callable, Iterable, Mapping

from aiohttp import web
from pydantic import BaseModel, Field
lazy from pydantic import PositiveInt

from berries.game.duration import GAME_TIMER_SECONDS_FORMAT, Duration
from berries.game.levels import LevelSide, local_sid_for_map_file, parse_mod_name
from berries.game.maps import Map
from berries.map_preview.navigation import OpenMapReq, PreviewNavigation
from berries.map_preview.responses import PreviewEntityResp, PreviewRoomResp
from berries.map_preview.session import PreviewAssets, PreviewSession
from pist import map_names
from pist.paths import PIST_DIR
from pist.routes import models as routes
from pist.timing import observe_map_decode, timed, timed_async
lazy from berries import map_layout
lazy from berries.entities import rules as entity_rules
lazy from berries.game.content import ContentPath
lazy from berries.game.levels import LevelRef, MapKey
lazy from berries.game.localizer import LocalizedDialogs
lazy from berries.game.map_data.binary import (
    MapStringDecodeWarning,
)
lazy from berries.game.saves.rooms import RoomStats
lazy from berries.map_entrances import MapEntranceRules
lazy from berries.map_preview.navigation import EntranceResp
lazy from pist import entity_stats
lazy from pist.routes.store import RouteStore


class MapPreviewMode(StrEnum):
    """One interaction mode exposed by the browser map preview."""

    EDIT_ROUTE = 'edit_route'
    PREVIEW = 'preview'


class _SaveRouteReq(BaseModel, strict=True, extra='forbid'):
    """One browser request to persist route and entity-exclusion edits."""

    rooms: list[str]
    room_counts: dict[str, PositiveInt] = Field(default_factory=dict, alias='roomCounts')
    excluded_entities: list[str] = Field(default_factory=list, alias='excludedEntities')


class _Contribution(BaseModel, frozen=True, extra='forbid'):
    key: str | None
    value: str | None


class _PreviewStatistic(BaseModel, frozen=True, extra='forbid'):
    label: str
    aggregation: entity_stats.EntityStatAggregation
    absent_value: str | None = Field(serialization_alias='absentValue')
    entries: list[_Contribution]


class _PreviewRoomResp(PreviewRoomResp[PreviewEntityResp], frozen=True):
    respawn_count: int = Field(serialization_alias='respawnCount')
    room_count: int = Field(serialization_alias='roomCount')
    first_clear_death: int | None = Field(default=None, serialization_alias='firstClearDeath')
    first_clear_time: str | None = Field(default=None, serialization_alias='firstClearTime')
    first_clear_cumulative_time: str | None = Field(
        default=None,
        serialization_alias='firstClearCumulativeTime',
    )


class _MapPreviewStateResp(BaseModel, frozen=True, extra='forbid'):
    """The complete browser state returned by the local map-preview server."""

    title: str
    rooms: tuple[_PreviewRoomResp, ...]
    selected: tuple[str, ...]
    statistics: list[_PreviewStatistic]
    excluded_entities: tuple[str, ...] = Field(serialization_alias='excludedEntities')
    missing_rooms: tuple[str, ...] = Field(serialization_alias='missingRooms')
    missing_exclusions: tuple[str, ...] = Field(serialization_alias='missingExclusions')
    first_clear_rooms: tuple[str | None, ...] = Field(serialization_alias='firstClearRooms')
    entrances: tuple[EntranceResp, ...]
    can_back: bool = Field(serialization_alias='canBack')
    can_forward: bool = Field(serialization_alias='canForward')
    can_home: bool = Field(serialization_alias='canHome')
    read_only: bool = Field(serialization_alias='readOnly')
    initial_mode: MapPreviewMode = Field(serialization_alias='initialMode')


def _blender_room_key(name: str) -> str:
    """Account for line endings normalized by Blender's YAML storage."""
    return name.replace('\r\n', '\n')


def _unique_blender_room_keys[T](items: Iterable[tuple[str, T]]) -> dict[str, T]:
    entries = [(_blender_room_key(name), value) for name, value in items]
    counts = Counter(key for key, _ in entries)
    return {key: value for key, value in entries if key and counts[key] == 1}


@dataclass(eq=False)
class _MapPreviewPage:
    """One map opened during a browser map-preview session."""

    map_file: ContentPath
    title: str
    layout: map_layout.MapLayout
    selected: frozenset[str]
    room_counts: Mapping[str, int]
    excluded_entities: frozenset[str]
    entity_keys: frozenset[str]
    missing_rooms: tuple[str, ...]
    missing_exclusions: tuple[str, ...]
    first_clear_rooms: tuple[str | None, ...]
    first_clear_room_deaths: Mapping[str, int]
    first_clear_room_times: Mapping[str, Duration]

    @classmethod
    def from_layout(
        cls,
        map_file: ContentPath,
        title: str,
        layout: map_layout.MapLayout,
        saved_route: routes.MapRoute | None,
        first_clear_rooms: Iterable[str],
        stats: RoomStats | None,
    ) -> _MapPreviewPage:
        """Translate Blender's room keys to the original names used by the preview."""
        room_names = layout.room_names
        room_names_by_key = _unique_blender_room_keys(
            (room.runtime_name, room.name) for room in layout.rooms
        )
        order = tuple(room_names_by_key.get(_blender_room_key(name)) for name in first_clear_rooms)
        deaths = {} if stats is None else _unique_blender_room_keys(stats.room_deaths.items())
        times = {} if stats is None else _unique_blender_room_keys(stats.room_times.items())
        keys = frozenset(entity.key for entity in layout.iter_entities() if entity.key is not None)
        route = saved_route.for_rooms(room_names) if saved_route is not None else None
        excluded = frozenset() if route is None else route.excluded_entities
        return cls(
            map_file=map_file,
            title=title,
            layout=layout,
            selected=frozenset(room for room in order if room is not None)
            if route is None
            else frozenset(route.rooms),
            room_counts={} if route is None else route.room_counts,
            excluded_entities=excluded & keys,
            entity_keys=keys,
            missing_rooms=()
            if saved_route is None
            else tuple(room for room in saved_route.rooms if room not in room_names),
            missing_exclusions=tuple(sorted(excluded - keys)),
            first_clear_rooms=order,
            first_clear_room_deaths={
                room_names_by_key[key]: death
                for key, death in deaths.items()
                if key in room_names_by_key
            },
            first_clear_room_times={
                room_names_by_key[key]: time
                for key, time in times.items()
                if key in room_names_by_key
            },
        )

    @property
    def first_clear_cumulative_times(self) -> dict[str, Duration]:
        """Return elapsed first-clear time through each room with a complete prefix."""
        elapsed = Duration()
        cumulative: dict[str, Duration] = {}
        for room in self.first_clear_rooms:
            if room is None:
                break
            if room in cumulative:
                continue
            room_time = self.first_clear_room_times.get(room)
            if room_time is None:
                break
            elapsed += room_time
            cumulative[room] = elapsed
        return cumulative


class MapPreview:
    """Serve a loopback preview, borrowing supplied Dialog and audit mappings."""

    def __init__(
        self,
        map_source: ContentPath | Map,
        layout: map_layout.MapLayout,
        *,
        title: str,
        first_clear_rooms: Iterable[str] = (),
        saved_route: routes.MapRoute | None = None,
        route_store: RouteStore | None = None,
        first_clear_lookup: Callable[[str, LevelSide], RoomStats | None] | None = None,
        audit_entities: Mapping[str, tuple[map_layout.MapPreviewEntity, ...]] | None = None,
        read_only: bool = False,
        initial_mode: MapPreviewMode = MapPreviewMode.EDIT_ROUTE,
        dialogs: LocalizedDialogs | None = None,
        lang: str = 'zh-cn',
        level_side: LevelRef | None = None,
        routable_maps: Mapping[str, LevelRef] | None = None,
        classification_rules: entity_rules.EntityRules | None = None,
        entrance_rules: MapEntranceRules | None = None,
        statistic_rules: entity_stats.EntityStatRules | None = None,
        on_map_warning: Callable[[Map, MapStringDecodeWarning], None] | None = None,
        on_route_saved: Callable[[routes.MapRoute], None] | None = None,
    ) -> None:
        map_file = map_source.file_path if isinstance(map_source, Map) else map_source
        self._first_clear_lookup = first_clear_lookup
        self._first_clear_cache: dict[MapKey, RoomStats | None] = {}
        self._navigation = PreviewNavigation(
            _MapPreviewPage.from_layout(
                map_file,
                title,
                layout,
                saved_route,
                first_clear_rooms,
                self._first_clear_stats(map_file, level_side),
            ),
            dialogs={} if dialogs is None else dialogs,
            lang=lang,
            maps=routable_maps,
            on_map_warning=on_map_warning,
            entity_rules=classification_rules,
            entrance_rules=entrance_rules,
            observe_decode=observe_map_decode,
        )
        self._route_store = route_store
        self._on_route_saved = on_route_saved
        self._audit_entities = {} if audit_entities is None else audit_entities
        self._read_only = read_only
        self._initial_mode = MapPreviewMode.PREVIEW if read_only else initial_mode
        if statistic_rules is not None and classification_rules is None:
            raise ValueError('Statistic rules require classification rules.')
        self._classification_rules = classification_rules
        self._statistic_rules = statistic_rules
        self._session = PreviewSession(
            PreviewAssets(
                'pist.map_preview',
                sprite_dir=PIST_DIR / 'sprites',
                scripts=('edit_state.js', 'overlays.js', 'room_list.js'),
            )
        )

    async def preview(self) -> None:
        """Open the browser GUI and wait until it is closed or navigated back past its start."""
        base = self._session.base_path
        await self._session.run(
            (
                web.get(f'{base}/state', self._state),
                web.post(f'{base}/open', self._open),
                web.post(f'{base}/back', self._back),
                web.post(f'{base}/forward', self._forward),
                web.post(f'{base}/home', self._home),
                web.post(f'{base}/save', self._save),
                web.post(f'{base}/cancel', self._cancel),
                web.post(f'{base}/abandon', self._abandon),
            )
        )

    async def _state(self, _: web.Request) -> web.Response:
        return self._state_response()

    def _state_response(self) -> web.Response:
        """Serialize the current page with the browser protocol's field aliases."""
        return web.json_response(self._state_data().model_dump(by_alias=True, exclude_none=True))

    @timed
    def _state_data(self) -> _MapPreviewStateResp:
        page = self._navigation.current
        cumulative_times = page.first_clear_cumulative_times
        return _MapPreviewStateResp(
            title=page.title,
            rooms=tuple(
                self._room_resp(room, page, cumulative_times) for room in page.layout.rooms
            ),
            selected=tuple(sorted(page.selected)),
            statistics=self._statistics(page.layout),
            excluded_entities=tuple(sorted(page.excluded_entities)),
            missing_rooms=page.missing_rooms,
            missing_exclusions=page.missing_exclusions,
            first_clear_rooms=page.first_clear_rooms,
            entrances=() if self._read_only else self._entrances(page.layout),
            can_back=self._navigation.can_back,
            can_forward=self._navigation.can_forward,
            can_home=self._navigation.can_back,
            read_only=self._read_only,
            initial_mode=self._initial_mode,
        )

    def _entrances(self, layout: map_layout.MapLayout) -> tuple[EntranceResp, ...]:
        """Apply Pist's side labels to the shared navigation's resolved entrances."""
        return tuple(
            entrance.model_copy(
                update={'target_title': map_names.side_name(entrance.target_title, target[1])}
            )
            if (target := self._navigation.maps.get(entrance.target_sid)) is not None
            else entrance
            for entrance in self._navigation.entrances(layout)
        )

    def _room_resp(
        self,
        room: map_layout.MapRoom,
        page: _MapPreviewPage,
        cumulative_times: Mapping[str, Duration],
    ) -> _PreviewRoomResp:
        """Project one decoded room into the browser protocol."""
        entities = (*room.entities, *self._audit_entities.get(room.name, ()))
        time = page.first_clear_room_times.get(room.name)
        cumulative_time = cumulative_times.get(room.name)
        return _PreviewRoomResp(
            name=room.name,
            x=room.x,
            y=room.y,
            width=room.width,
            height=room.height,
            background=room.background,
            solids=room.solids,
            entities=tuple(PreviewEntityResp.from_entity(entity) for entity in entities),
            respawns=room.respawns,
            respawn_count=len(room.respawns),
            room_count=page.room_counts.get(room.name, 1),
            first_clear_death=page.first_clear_room_deaths.get(room.name),
            first_clear_time=None if time is None else format(time, GAME_TIMER_SECONDS_FORMAT),
            first_clear_cumulative_time=None
            if cumulative_time is None
            else format(cumulative_time, GAME_TIMER_SECONDS_FORMAT),
        )

    def _statistics(self, layout: map_layout.MapLayout) -> list[_PreviewStatistic]:
        """Group all classified instances independently of their visibility on the canvas."""
        rules = self._classification_rules
        if rules is None or self._statistic_rules is None:
            return []
        groups: defaultdict[str, list[_Contribution]] = defaultdict(list)
        for entity in layout.iter_entities():
            for name, _, value in self._statistic_rules.iter_matches(entity.kind, rules):
                groups[name].append(_Contribution(key=entity.key, value=value))
        return [
            _PreviewStatistic(
                label=rules.kinds[rule.kind].label,
                aggregation=rule.aggregation,
                absent_value=rule.absent_value,
                entries=groups[name],
            )
            for name, rule in self._statistic_rules.stats.items()
            if name in groups
        ]

    @timed_async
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
        target_level_side = (target_level, target_side)
        target = target_level[target_side]
        try:
            stats = self._first_clear_stats(target.file_path, target_level_side)
        except ValueError as error:
            return web.json_response({'error': str(error)}, status=400)
        try:
            saved_route = (
                self._route_store.load(target.file_path.as_posix())
                if self._route_store is not None
                else None
            )
        except ValueError as error:
            return web.json_response({'error': str(error)}, status=500)
        self._navigation.append(
            _MapPreviewPage.from_layout(
                target.file_path,
                map_names.side_name(
                    self._navigation.localizer.level_name(target_level, fallback=True), target_side
                ),
                layout,
                saved_route,
                () if stats is None else stats.room_order,
                stats,
            )
        )
        return self._state_response()

    async def _back(self, _: web.Request) -> web.Response:
        if not self._navigation.back():
            self._session.close()
            return web.json_response({'closed': True})
        return self._state_response()

    async def _forward(self, _: web.Request) -> web.Response:
        if not self._navigation.forward():
            return web.json_response({'error': '没有可前进的地图。'}, status=400)
        return self._state_response()

    async def _home(self, _: web.Request) -> web.Response:
        self._navigation.home()
        return self._state_response()

    @timed_async
    async def _save(self, req: web.Request) -> web.Response:
        if self._read_only:
            return web.json_response({'error': '只读预览不能保存路线。'}, status=400)
        saved = await self._saved_selection(req)
        if saved is None:
            return web.json_response({'error': '无效的地图预览保存内容。'}, status=400)
        selected, excluded_entities, room_counts = saved
        page = self._navigation.current
        route = routes.MapRoute(
            map_file=page.map_file.as_posix(),
            rooms=tuple(room.name for room in page.layout.rooms if room.name in selected),
            room_counts=room_counts,
            excluded_entities=excluded_entities,
        )
        if self._route_store is not None:
            try:
                self._route_store.save(route)
            except (sqlite3.Error, OSError, RuntimeError, ValueError) as error:
                return web.json_response({'error': f'路线保存失败：{error}'}, status=500)
        page.selected = selected
        page.room_counts = room_counts
        page.excluded_entities = excluded_entities
        page.missing_rooms = ()
        page.missing_exclusions = ()
        if self._on_route_saved is not None:
            self._on_route_saved(route)
        return web.json_response({'ok': True})

    async def _cancel(self, _: web.Request) -> web.Response:
        """Discard current browser edits by returning the most recently saved state."""
        return self._state_response()

    async def _abandon(self, _: web.Request) -> web.Response:
        """End a browser session without changing its most recently saved routes."""
        self._session.close()
        return web.json_response({'ok': True})

    async def _saved_selection(
        self, req: web.Request
    ) -> tuple[frozenset[str], frozenset[str], dict[str, int]] | None:
        try:
            data = _SaveRouteReq.model_validate(await req.json())
        except ValueError, web.HTTPException:
            return None
        page = self._navigation.current
        selected = frozenset(data.rooms)
        excluded = frozenset(data.excluded_entities)
        if (
            not selected <= page.layout.room_names
            or not excluded <= page.entity_keys
            or not data.room_counts.keys() <= selected
        ):
            return None
        return (
            selected,
            excluded,
            {room: count for room, count in data.room_counts.items() if count != 1},
        )

    def _first_clear_stats(
        self,
        map_file: ContentPath,
        level_side: LevelRef | None,
    ) -> RoomStats | None:
        if self._first_clear_lookup is None:
            return None
        if level_side is not None:
            return self._lookup_first_clear(level_side[0].sid, level_side[1])

        # A path-only preview may be an independent level or a side of another level.
        sid = local_sid_for_map_file(map_file)
        stats = self._lookup_first_clear(sid, LevelSide.A)
        parsed = parse_mod_name(map_file.stem)
        if parsed.local_side is LevelSide.A:
            return stats
        prefix = sid.removesuffix(map_file.stem)
        for stem in parsed.local_base_stems():
            candidate = self._lookup_first_clear(prefix + stem, parsed.local_side)
            if candidate is not None:
                if stats is not None:
                    return None
                stats = candidate
        return stats

    def _lookup_first_clear(self, sid: str, side: LevelSide) -> RoomStats | None:
        assert self._first_clear_lookup is not None
        key = sid, side
        if key not in self._first_clear_cache:
            self._first_clear_cache[key] = self._first_clear_lookup(sid, side)
        return self._first_clear_cache[key]
