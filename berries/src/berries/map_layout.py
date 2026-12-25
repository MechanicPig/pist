"""Interpret decoded maps as reusable preview layouts."""

import re
from dataclasses import dataclass, field
lazy from collections.abc import Iterable, Iterator, Mapping
lazy from pathlib import Path
lazy from typing import Self

from collex.proxy import MappingProxy

from .entities import classification, config
from .game import map_data as source
from .game.maps import VanillaMap, runtime_room_name
from .map_entrances import MapEntranceSource, load_default_map_entrance_rules
lazy from .entities import rules
lazy from .game.map_data import AttrValue, MapData, MapElement, NumericAttrValue
lazy from .game.maps import Map
lazy from .map_entrances import MapEntranceRules
lazy from .types import StrPath

LAYER_ENTRANCE_SOURCES = MappingProxy(
    {
        'entities': MapEntranceSource.ENTITY,
        'triggers': MapEntranceSource.TRIGGER,
    }
)


@dataclass(frozen=True, slots=True)
class MapPreviewEntity:
    """One classified entity projected into a map-preview room."""

    x: NumericAttrValue
    y: NumericAttrValue
    kind: str
    sprite: str | None = None
    key: str | None = None
    entity_name: str | None = None
    attrs: Mapping[str, AttrValue] | None = None


@dataclass(frozen=True, slots=True)
class MapRespawn:
    """One editor-defined player respawn point within a map room."""

    x: int | float
    y: int | float


@dataclass(frozen=True, slots=True)
class MapEntrance:
    """One explicit in-game map transition from a room to another map SID."""

    room: str
    target_sid: str
    x: NumericAttrValue | None = None
    y: NumericAttrValue | None = None
    width: NumericAttrValue | None = None
    height: NumericAttrValue | None = None
    source: MapEntranceSource | None = None
    element_name: str | None = None
    attrs: Mapping[str, AttrValue] | None = None


@dataclass(frozen=True, slots=True)
class MapRoom:
    """One map room, with optional editor-space bounds for route previewing."""

    name: str
    x: int | None
    y: int | None
    width: int | None
    height: int | None
    background: tuple[str, ...] = ()
    solids: tuple[str, ...] = ()
    entities: tuple[MapPreviewEntity, ...] = ()
    respawns: tuple[MapRespawn, ...] = ()
    _everest_room_tags: bool = field(default=True, kw_only=True, repr=False)

    @classmethod
    def from_element(
        cls,
        room: MapElement,
        entities: tuple[MapPreviewEntity, ...] = (),
        *,
        everest_room_tags: bool = True,
    ) -> Self:
        """Read one room's geometry and spawns without running entity classification."""
        return cls(
            name=_str_attr(room.attrs.get('name')),
            x=_int_attr(room.attrs.get('x')),
            y=_int_attr(room.attrs.get('y')),
            width=_int_attr(room.attrs.get('width')),
            height=_int_attr(room.attrs.get('height')),
            background=_tile_rows(room, 'bg'),
            solids=_tile_rows(room, 'solids'),
            entities=entities,
            respawns=_room_respawns(room),
            _everest_room_tags=everest_room_tags,
        )

    @property
    def runtime_name(self) -> str:
        """Return the in-game room name, interpreting Everest name tags where applicable."""
        return runtime_room_name(self.name, everest_room_tags=self._everest_room_tags)

    @property
    def has_bounds(self) -> bool:
        """Return whether this room has all four editor-space bounds."""
        return None not in (self.x, self.y, self.width, self.height)

    @property
    def runtime_bounds(self) -> tuple[int, int, int, int] | None:
        """LevelData.Bounds as world-pixel left, top, exclusive right and bottom."""
        if self.x is None or self.y is None or self.width is None or self.height is None:
            return None
        height = 180 if self.height == 184 else self.height
        return self.x, self.y, self.x + self.width, self.y + height

    def iter_solid_spans(self) -> Iterator[tuple[int, int, int, int]]:
        """Yield horizontal runs of nonzero foreground tiles as half-open world rectangles.

        Only the room's stored solids are included. LevelLoader also fills space
        between rooms, and entities may independently change runtime collisions.
        """
        if self.x is None or self.y is None:
            return
        # LevelData.TileBounds uses integer division truncated toward zero.
        left, top = int(self.x / 8) * 8, int(self.y / 8) * 8
        for i, row in enumerate(self.solids):
            y = top + 8 * i
            for run in re.finditer('[^0]+', row):
                yield left + 8 * run.start(), y, left + 8 * run.end(), y + 8


@dataclass(frozen=True)
class MapLayout:
    """The rooms belonging to one decoded map."""

    rooms: tuple[MapRoom, ...]
    entrances: tuple[MapEntrance, ...] = ()
    unplaced_entities: tuple[classification.ClassifiedEntity, ...] = ()

    def iter_entities(self) -> Iterator[MapPreviewEntity | classification.ClassifiedEntity]:
        """Include classified instances that cannot be drawn without coordinates."""
        for room in self.rooms:
            yield from room.entities
        yield from self.unplaced_entities

    @classmethod
    def from_bin_map(
        cls,
        map_data: MapData,
        *,
        entrance_rules: MapEntranceRules | None = None,
        entity_rules: rules.EntityRules | None = None,
        everest_room_tags: bool = True,
    ) -> Self:
        """Extract rooms from a decoded map, interpreting Everest room tags by default."""
        if map_data.root.child('levels') is None:
            return cls(())
        rule_set = config.load_default_entity_rules() if entity_rules is None else entity_rules
        entities = classification.classify_map_entities(map_data, rule_set=rule_set)
        preview_entities_by_room, unplaced = _preview_entities_by_room(entities)
        rooms = tuple(
            MapRoom.from_element(
                room,
                preview_entities_by_room.get(_str_attr(room.attrs.get('name')), ()),
                everest_room_tags=everest_room_tags,
            )
            for room in map_data.iter_rooms()
        )
        entrance_rule_set = (
            load_default_map_entrance_rules() if entrance_rules is None else entrance_rules
        )
        return cls(rooms, _map_entrances(map_data.iter_rooms(), entrance_rule_set), unplaced)

    @classmethod
    def from_map(
        cls,
        map_file: Map,
        *,
        entity_rules: rules.EntityRules | None = None,
        entrance_rules: MapEntranceRules | None = None,
        observe_decode: source.MapDecodeObserver | None = None,
    ) -> Self:
        """Read one active Game or Mod map through its typed content source."""
        return cls.from_bin_map(
            source.load_map_data(map_file, observe_decode=observe_decode),
            entity_rules=entity_rules,
            entrance_rules=entrance_rules,
            everest_room_tags=not isinstance(map_file, VanillaMap),
        )

    @classmethod
    def from_path(
        cls,
        path: Path,
        map_file: StrPath,
        *,
        entity_rules: rules.EntityRules | None = None,
        entrance_rules: MapEntranceRules | None = None,
        everest_room_tags: bool = True,
    ) -> Self:
        """Read one map layout from a Mod archive, Mod directory, or Game Content directory."""
        return cls.from_bin_map(
            source.load_map_data_from_path(path, map_file),
            entity_rules=entity_rules,
            entrance_rules=entrance_rules,
            everest_room_tags=everest_room_tags,
        )

    @property
    def room_names(self) -> frozenset[str]:
        """Return all room names available for route selection."""
        return frozenset(room.name for room in self.rooms)


def _room_respawns(room: MapElement) -> tuple[MapRespawn, ...]:
    entities = room.child('entities')
    if entities is None:
        return ()
    result: list[MapRespawn] = []
    for entity in entities.children:
        if entity.name != 'player':
            continue
        x = _int_attr(entity.attrs.get('x'))
        y = _int_attr(entity.attrs.get('y'))
        if x is not None and y is not None:
            result.append(MapRespawn(x, y))
    return tuple(result)


def _map_entrances(
    rooms: Iterable[MapElement], entrance_rules: MapEntranceRules
) -> tuple[MapEntrance, ...]:
    """Extract configured static map entrances from room entities and triggers."""
    result: list[MapEntrance] = []
    for room in rooms:
        room_name = _str_attr(room.attrs.get('name'))
        for layer in room.children:
            source = _entrance_source(layer.name)
            if source is None:
                continue
            for item in layer.children:
                rule = entrance_rules.match(source, item.name, item.attrs)
                if rule is None:
                    continue
                target_sid = item.attrs.get(rule.target_attr)
                x = rule.region.x.resolve(item.attrs)
                y = rule.region.y.resolve(item.attrs)
                if not isinstance(target_sid, str) or not target_sid or x is None or y is None:
                    continue
                width = (
                    rule.region.width.resolve(item.attrs) if rule.region.width is not None else None
                )
                height = (
                    rule.region.height.resolve(item.attrs)
                    if rule.region.height is not None
                    else None
                )
                result.append(
                    MapEntrance(
                        room_name,
                        target_sid,
                        x=x,
                        y=y,
                        width=width,
                        height=height,
                        source=source,
                        element_name=item.name,
                        attrs=item.attrs,
                    )
                )
    return tuple(result)


def _entrance_source(layer_name: str) -> MapEntranceSource | None:
    return LAYER_ENTRANCE_SOURCES.get(layer_name)


def _preview_entities_by_room(
    entities: Iterable[classification.ClassifiedEntity],
) -> tuple[dict[str, tuple[MapPreviewEntity, ...]], tuple[classification.ClassifiedEntity, ...]]:
    unplaced: list[classification.ClassifiedEntity] = []
    result: dict[str, list[MapPreviewEntity]] = {}
    for entity in entities:
        if entity.x is None or entity.y is None:
            unplaced.append(entity)
            continue
        result.setdefault(entity.room, []).append(
            MapPreviewEntity(
                x=entity.x,
                y=entity.y,
                kind=entity.kind,
                sprite=entity.sprite,
                key=entity.key,
                entity_name=entity.name,
                attrs=entity.attrs,
            )
        )
    return {room: tuple(entities) for room, entities in result.items()}, tuple(unplaced)


def _tile_rows(room: MapElement, name: str) -> tuple[str, ...]:
    layer = room.child(name)
    if layer is None:
        return ()
    text = layer.attrs.get('innerText')
    return tuple(text.splitlines()) if isinstance(text, str) else ()


def _str_attr(value: object) -> str:
    return value if isinstance(value, str) else ''


def _int_attr(value: object) -> int | None:
    return value if type(value) is int else None


def _number_attr(value: object) -> NumericAttrValue | None:
    if type(value) is int:
        return value
    if type(value) is float:
        return value
    return None
