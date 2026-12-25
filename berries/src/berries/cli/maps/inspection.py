"""Query raw map records, keeping absent attributes and node order intact."""

from collections import Counter
from dataclasses import dataclass
lazy from collections.abc import Iterable, Iterator
lazy from typing import Literal

from berries.game.map_data.model import named_room
from berries.game.maps import runtime_room_name
from berries.map_layout import MapRoom
lazy from berries.cli.output import Record
lazy from berries.game.map_data import AttrValue, MapElement, NumericAttrValue

lazy from .sources import MapSource

type Group = Literal['entities', 'triggers']
type Bounds = tuple[int, int, int, int]


def _number(value: AttrValue | None) -> NumericAttrValue | None:
    return value if type(value) is int or type(value) is float else None


def _world(room: MapElement, entity: MapElement, axis: str) -> NumericAttrValue | None:
    base = _number(room.attrs.get(axis))
    offset = _number(entity.attrs.get(axis))
    return None if base is None or offset is None else base + offset


def _items(room: MapElement, group: str) -> Iterator[MapElement]:
    for child in room.children:
        if child.name == group:
            yield from child.children


def _matches_room(
    name: str | None, names: list[str] | None, *, everest_room_tags: bool = True
) -> bool:
    if names is None or name in names:
        return True
    return (
        name is not None and runtime_room_name(name, everest_room_tags=everest_room_tags) in names
    )


def _rooms(source: MapSource, names: list[str] | None) -> Iterator[MapElement]:
    for room in source.read().iter_rooms():
        if _matches_room(named_room(room), names, everest_room_tags=source.everest_room_tags):
            yield room


def rooms(
    sources: Iterable[MapSource],
    names: list[str] | None,
    *,
    at: tuple[int, int] | None,
    attrs: bool,
) -> Iterator[Record]:
    for source in sources:
        for room in _rooms(source, names):
            layout = MapRoom.from_element(room, everest_room_tags=source.everest_room_tags)
            bounds = layout.runtime_bounds
            if at is not None and (
                bounds is None
                or not (bounds[0] <= at[0] < bounds[2] and bounds[1] <= at[1] < bounds[3])
            ):
                continue
            row: Record = {
                **source.location(),
                'room': named_room(room),
                'runtime_name': layout.runtime_name,
                'bounds': bounds,
                'spawns': [
                    [layout.x + p.x, layout.y + p.y]
                    for p in layout.respawns
                    if layout.x is not None and layout.y is not None
                ],
            }
            row.update(
                entity_count=sum(1 for _ in _items(room, 'entities')),
                trigger_count=sum(1 for _ in _items(room, 'triggers')),
            )
            if attrs:
                row['attrs'] = dict(room.attrs)
            yield row


def _validate_bounds(bounds: Bounds | None) -> None:
    if bounds and (bounds[2] <= 0 or bounds[3] <= 0):
        raise ValueError('--bounds 的宽度和高度必须为正数')


def solids(
    sources: Iterable[MapSource], names: list[str] | None, bounds: Bounds | None
) -> Iterator[Record]:
    _validate_bounds(bounds)
    for source in sources:
        for room in _rooms(source, names):
            layout = MapRoom.from_element(room, everest_room_tags=source.everest_room_tags)
            for left, top, right, bottom in layout.iter_solid_spans():
                if bounds is not None:
                    x, y, width, height = bounds
                    if right <= x or left >= x + width or bottom <= y or top >= y + height:
                        continue
                yield {
                    **source.location(),
                    'room': named_room(room),
                    'left': left,
                    'top': top,
                    'right': right,
                    'bottom': bottom,
                }


def _entity_record(room: MapElement, entity: MapElement) -> Record:
    return {
        'name': entity.name,
        'id': entity.attrs.get('id'),
        'world_x': _world(room, entity, 'x'),
        'world_y': _world(room, entity, 'y'),
        'attrs': dict(entity.attrs),
        'nodes': [dict(node.attrs) for node in entity.children if node.name == 'node'],
    }


def _matches(value: AttrValue | None, expected: str) -> bool:
    if isinstance(value, bool):
        return expected.lower() == str(value).lower()
    return value is not None and str(value) == expected


@dataclass(frozen=True)
class EntityFilter:
    rooms: list[str] | None
    group: Group | None
    names: list[str] | None
    contains: str | None
    attrs: list[tuple[str, str]] | None
    bounds: Bounds | None

    def __post_init__(self) -> None:
        _validate_bounds(self.bounds)

    def _matches(self, room: MapElement, item: MapElement) -> bool:
        if self.names is not None and item.name not in self.names:
            return False
        if self.contains is not None and self.contains not in item.name:
            return False
        if self.attrs and not all(_matches(item.attrs.get(k), v) for k, v in self.attrs):
            return False
        if self.bounds:
            left, top, width, height = self.bounds
            x, y = _world(room, item, 'x'), _world(room, item, 'y')
            return (
                x is not None
                and y is not None
                and left <= x < left + width
                and top <= y < top + height
            )
        return True

    def _iter_matches(self, source: MapSource) -> Iterator[tuple[MapElement, str, MapElement]]:
        for room in _rooms(source, self.rooms):
            for group in room.children:
                if group.name not in ('entities', 'triggers'):
                    continue
                if self.group is not None and group.name != self.group:
                    continue
                for item in group.children:
                    if self._matches(room, item):
                        yield room, group.name, item

    def records(
        self, sources: Iterable[MapSource], *, count: bool, by_attr: str | None
    ) -> Iterator[Record]:
        for source in sources:
            counts: Counter[tuple[str, str, type, AttrValue | None]] = Counter()
            for room, group, item in self._iter_matches(source):
                if count or by_attr is not None:
                    value = item.attrs.get(by_attr) if by_attr is not None else None
                    # Keep True, 1 and 1.0 in separate groups.
                    counts[group, item.name, type(value), value] += 1
                else:
                    yield {
                        **source.location(),
                        'room': named_room(room),
                        'group': group,
                        **_entity_record(room, item),
                    }
            for (group, name, _, value), total in counts.items():
                row = source.location()
                row.update(group=group, name=name, count=total)
                if by_attr is not None:
                    row.update(attribute=by_attr, value=value)
                yield row


def metadata(sources: Iterable[MapSource]) -> Iterator[Record]:
    for source in sources:
        data = source.read()
        meta = data.root.child('meta')
        yield {
            **source.location(),
            'package': data.package,
            'meta': dict(meta.attrs) if meta is not None else None,
            'sidecar': source.sidecar(),
        }
