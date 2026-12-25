"""Classify map entities and explain their matching rules."""

from dataclasses import dataclass
from enum import StrEnum
from typing import cast
lazy from collections.abc import Iterator, Mapping, Sequence, Set as AbstractSet

from berries.game.map_data import NumericAttrValue
from berries.game.maps import runtime_room_name
from berries.map_entity_id import MapEntityID
lazy from berries.game.map_data import AttrValue, MapData, MapElement

lazy from . import rules


@dataclass(frozen=True, slots=True)
class ClassifiedEntity:
    """One classified map entity, with enough data to trace its source."""

    room: str
    name: str
    entity_id: int | None
    x: NumericAttrValue | None
    y: NumericAttrValue | None
    attrs: Mapping[str, AttrValue]
    kind: str
    sprite: str | None

    @property
    def key(self) -> str | None:
        """Return the raw map key used by previews and route exclusions."""
        if self.entity_id is None:
            return None
        return str(MapEntityID(self.room, self.entity_id))


class EntityRuleStatus(StrEnum):
    """How an entity relates to the configured classification rules."""

    MATCHED = 'matched'
    EXCLUDED = 'excluded'
    UNMATCHED = 'unmatched'


@dataclass(frozen=True, slots=True)
class MapEntityExplanation:
    """One room entity and its exact matching rule, if any.

    The element and rule are borrowed from the supplied map and rule set; this
    result does not copy or freeze their nested attributes.
    """

    room: str
    element: MapElement
    rule: rules.EntityRule | None

    @property
    def status(self) -> EntityRuleStatus:
        """Distinguish an explicit exclusion from an absent matching rule."""
        if self.rule is None:
            return EntityRuleStatus.UNMATCHED
        return EntityRuleStatus.EXCLUDED if self.rule.kind is None else EntityRuleStatus.MATCHED


class CollectedEntityRuleIssueStatus(StrEnum):
    """A discrepancy between saved pickup IDs and the current map's rules."""

    UNMATCHED = 'unmatched'
    EXCLUDED = 'excluded'
    NOT_FOUND = 'not_found'


@dataclass(frozen=True, slots=True)
class CollectedEntityRuleIssue:
    """One missing pickup or a pickup not supported by the active rules."""

    collected_id: MapEntityID
    status: CollectedEntityRuleIssueStatus
    entity_name: str | None = None
    attrs: dict[str, AttrValue] | None = None
    meta: dict[str, AttrValue] | None = None
    raw_room: str | None = None


@dataclass(frozen=True, slots=True)
class CollectedEntityRuleCheck:
    """A saved pickup's current entity and matching rule, including successful matches.

    Entity, rule and metadata references are borrowed from the supplied inputs.
    Applications can inspect these facts without rescanning the map or supplying
    application-specific review callbacks to the classification layer.
    """

    collected_id: MapEntityID
    entity: MapElement | None
    rule: rules.EntityRule | None
    meta: Mapping[str, AttrValue]
    raw_room: str | None = None

    @property
    def issue(self) -> CollectedEntityRuleIssue | None:
        """Return a detached discrepancy, or None for a classified pickup."""
        if self.entity is None:
            return CollectedEntityRuleIssue(
                self.collected_id, CollectedEntityRuleIssueStatus.NOT_FOUND
            )
        if self.rule is not None and self.rule.kind is not None:
            return None
        status = (
            CollectedEntityRuleIssueStatus.UNMATCHED
            if self.rule is None
            else CollectedEntityRuleIssueStatus.EXCLUDED
        )
        return CollectedEntityRuleIssue(
            self.collected_id,
            status,
            self.entity.name,
            dict(self.entity.attrs),
            dict(self.meta) or None,
            self.raw_room,
        )


def iter_entity_instances(
    map_data: MapData, *, everest_room_tags: bool = True
) -> Iterator[tuple[MapEntityID, str, MapElement]]:
    """Yield runtime IDs, raw room names and entities, including unclassified duplicates."""
    for room in map_data.iter_rooms():
        raw_room = _str_attr(room.attrs.get('name'))
        name = runtime_room_name(raw_room, everest_room_tags=everest_room_tags)
        for entity in _room_entities(room):
            if (entity_id := _int_attr(entity.attrs.get('id'))) is not None:
                yield MapEntityID(name, entity_id), raw_room, entity


def check_collected_entity_rules(
    map_data: MapData,
    collected: AbstractSet[MapEntityID],
    *,
    rule_set: rules.EntityRules,
    everest_room_tags: bool = True,
) -> tuple[CollectedEntityRuleCheck, ...]:
    """Resolve saved pickup IDs and their rules in stable room/ID order.

    Include successful matches and missing entities. Only selected room entities
    are checked; no human-review state is consulted. Duplicate map IDs retain the
    last occurrence, as in the existing lookup; uniqueness checks are separate.
    """
    by_id = {
        key: (room, entity)
        for key, room, entity in iter_entity_instances(
            map_data, everest_room_tags=everest_room_tags
        )
        if key in collected
    }
    metadata = map_mode_metadata(map_data.root)
    checks: list[CollectedEntityRuleCheck] = []
    for collected_id in sorted(collected, key=lambda item: (item.room, item.entity_id)):
        room, entity = by_id.get(collected_id, (None, None))
        rule = None
        if entity is not None:
            rule = rule_set.matching_entity_rule(entity.name, entity.attrs, meta=metadata)
        checks.append(CollectedEntityRuleCheck(collected_id, entity, rule, metadata, room))
    return tuple(checks)


def collected_entity_rule_issues(
    map_data: MapData,
    collected: AbstractSet[MapEntityID],
    *,
    rule_set: rules.EntityRules,
    everest_room_tags: bool = True,
) -> tuple[CollectedEntityRuleIssue, ...]:
    """Find saved pickup IDs that are missing, unmatched or explicitly excluded."""
    return tuple(
        issue
        for check in check_collected_entity_rules(
            map_data, collected, rule_set=rule_set, everest_room_tags=everest_room_tags
        )
        if (issue := check.issue) is not None
    )


def classify_map_entities(
    map_data: MapData,
    *,
    rule_set: rules.EntityRules,
) -> Iterator[ClassifiedEntity]:
    """Yield configured entities in all rooms of a decoded map."""
    metadata = map_mode_metadata(map_data.root)
    for room, entity in _map_entities(map_data):
        kind = rule_set.entity_kind(entity.name, entity.attrs, meta=metadata)
        if kind is not None:
            yield _classified_entity(room, entity, kind, rule_set.kind_sprite(kind))


def explain_map_entities(
    map_data: MapData,
    *,
    rule_set: rules.EntityRules,
) -> Iterator[MapEntityExplanation]:
    """Explain every room entity in file order without guessing unknown kinds.

    Includes unmatched and explicitly excluded entities, including those without
    editor IDs. Only room entities are classified; triggers remain available
    through the raw MapData tree. Map identity is owned by the caller.
    """
    metadata = map_mode_metadata(map_data.root)
    for room, entity in _map_entities(map_data):
        yield MapEntityExplanation(
            room,
            entity,
            rule_set.matching_entity_rule(entity.name, entity.attrs, meta=metadata),
        )


def map_mode_metadata(root: MapElement) -> Mapping[str, AttrValue]:
    """Borrow the active mode metadata used by Game entity behavior."""
    metadata = root.child('meta')
    if metadata is None:
        return frozendict()
    mode = metadata.child('mode')
    return frozendict() if mode is None else mode.attrs


def _map_entities(map_data: MapData) -> Iterator[tuple[str, MapElement]]:
    """Yield room entities in their original room and sibling order."""
    for room in map_data.iter_rooms():
        room_name = _str_attr(room.attrs.get('name'))
        for entity in _room_entities(room):
            yield room_name, entity


def _room_entities(room: MapElement) -> Sequence[MapElement]:
    entities = room.child('entities')
    return () if entities is None else entities.children


def _classified_entity(
    room: str, entity: MapElement, kind: str, sprite: str | None
) -> ClassifiedEntity:
    entity_id = entity.attrs.get('id')
    x = entity.attrs.get('x')
    y = entity.attrs.get('y')
    return ClassifiedEntity(
        room=room,
        name=entity.name,
        entity_id=_int_attr(entity_id),
        x=_number_attr(x),
        y=_number_attr(y),
        attrs=dict(entity.attrs),
        kind=kind,
        sprite=sprite,
    )


def _str_attr(value: AttrValue | None) -> str:
    return value if isinstance(value, str) else ''


def _int_attr(value: AttrValue | None) -> int | None:
    return cast(int, value) if type(value) is int else None


def _number_attr(value: AttrValue | None) -> NumericAttrValue | None:
    return cast(NumericAttrValue, value) if type(value) in {int, float} else None
