"""Apply the personal record application's entity-stat projection rules."""

import tomllib
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
lazy from collections.abc import Iterator, Mapping, Set as AbstractSet
lazy from typing import Annotated

from pydantic import BaseModel, Field, ValidationError, model_validator
lazy from pydantic import StringConstraints

from berries.entities.classification import (
    classify_map_entities,
    iter_entity_instances,
)
from berries.game.maps import runtime_room_name
from berries.map_entity_id import MapEntityID
lazy from berries.entities.rules import EntityRules
lazy from berries.game.map_data import MapData

from .records.fields import RECORD_ATTRIBUTES
from .timing import timed_detail
lazy from .types import CellValue, RecordValues

ENTITY_STATS_PATH = Path(__file__).parent / 'data' / 'entity_stats.toml'

type _StrippedNonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class EntityStatAggregation(StrEnum):
    """How the personal application aggregates one classified kind subtree."""

    COUNT = 'count'
    EXIST = 'exist'
    SELECT = 'select'


class EntityStatRule(BaseModel, frozen=True, extra='forbid'):
    """One personal statistic and its destination record field."""

    kind: _StrippedNonEmptyStr
    aggregation: EntityStatAggregation
    table: _StrippedNonEmptyStr
    field: _StrippedNonEmptyStr
    values: dict[_StrippedNonEmptyStr, _StrippedNonEmptyStr] = Field(default_factory=dict)
    absent_value: _StrippedNonEmptyStr | None = Field(
        default=None, description='Select value used only when no entity matches the statistic.'
    )

    @model_validator(mode='after')
    def validate_values(self) -> EntityStatRule:
        if self.aggregation is EntityStatAggregation.SELECT:
            if not self.values:
                raise ValueError('A select statistic requires at least one kind value.')
        elif self.values:
            raise ValueError('Only a select statistic can define kind values.')
        if self.absent_value is not None and self.aggregation is not EntityStatAggregation.SELECT:
            raise ValueError('Only a select statistic can define an absent value.')
        return self


class EntityStatRules(BaseModel, frozen=True, extra='forbid'):
    """The personal application's complete entity-stat projection rules."""

    stats: dict[str, EntityStatRule] = Field(default_factory=dict)

    @model_validator(mode='after')
    def validate_targets(self) -> EntityStatRules:
        targets: dict[tuple[str, str], str] = {}
        for name, rule in self.stats.items():
            target = (rule.table, rule.field)
            if (existing := targets.setdefault(target, name)) != name:
                raise ValueError(
                    f'Record field {rule.table!r}/{rule.field!r} is configured by both '
                    f'{existing!r} and {name!r}.'
                )
        return self

    def iter_matches(
        self, kind: str, entity_rules: EntityRules
    ) -> Iterator[tuple[str, EntityStatRule, str | None]]:
        """Yield every statistic a classified instance contributes to and its select value."""
        for name, rule in self.stats.items():
            if entity_rules.kind_is_a(kind, rule.kind):
                value = select_value_for_kind(kind, rule, entity_rules) if rule.values else None
                yield name, rule, value

    def validate_kinds(self, entity_rules: EntityRules) -> None:
        """Reject references invalidated by a public entity-rule update."""
        for name, rule in self.stats.items():
            if rule.kind not in entity_rules.kinds:
                raise ValueError(f'Unknown kind {rule.kind!r} in entity statistic {name!r}.')
            for kind in rule.values:
                if kind not in entity_rules.kinds:
                    raise ValueError(f'Unknown select kind {kind!r} in entity statistic {name!r}.')
                if not entity_rules.kind_is_a(kind, rule.kind):
                    raise ValueError(
                        f'Select kind {kind!r} is outside the {rule.kind!r} subtree in '
                        f'entity statistic {name!r}.'
                    )


@dataclass(frozen=True)
class SelectConflict:
    """Distinct select values competing for one personal record field."""

    stat: str
    rule: EntityStatRule
    values: frozenset[str]


@dataclass(frozen=True)
class MapEntityStats:
    """Entity summaries produced by the personal application's statistic rules."""

    rules: EntityStatRules = field(default_factory=EntityStatRules)
    counts: Mapping[str, int] = frozendict()
    existing_stats: frozenset[str] = field(default_factory=frozenset)
    selected_stats: frozenset[str] = field(default_factory=frozenset)
    select_values: Mapping[str, frozenset[str]] = frozendict()
    instance_ids: Mapping[str, frozenset[MapEntityID]] = frozendict()
    duplicate_instance_ids: frozenset[MapEntityID] = field(default_factory=frozenset)

    def count(self, stat: str) -> int:
        return self.counts.get(stat, 0)

    def exists(self, stat: str) -> bool:
        return stat in self.existing_stats

    def has_stat(self, stat: str) -> bool:
        return stat in self.counts or stat in self.existing_stats or stat in self.selected_stats

    def all_instances_collected(self, stat: str, collected: AbstractSet[MapEntityID]) -> bool:
        """Confirm every counted instance by ID, rejecting missing or duplicate identities."""
        ids = self.instance_ids.get(stat, frozenset())
        return (
            len(ids) == self.count(stat)
            and ids.isdisjoint(self.duplicate_instance_ids)
            and ids <= collected
        )

    @property
    def select_conflicts(self) -> tuple[SelectConflict, ...]:
        return tuple(
            SelectConflict(name, self.rules.stats[name], values)
            for name, values in sorted(self.select_values.items())
            if len(values) > 1
        )

    @property
    def record_values(self) -> RecordValues:
        values: RecordValues = {}
        for name, rule in self.rules.stats.items():
            match rule.aggregation:
                case EntityStatAggregation.COUNT:
                    value: int | bool | str = self.count(name)
                case EntityStatAggregation.EXIST:
                    value = self.exists(name)
                case EntityStatAggregation.SELECT:
                    selected = self.select_values.get(name, frozenset())
                    if not self.has_stat(name) and rule.absent_value is not None:
                        value = rule.absent_value
                    elif len(selected) == 1:
                        value = next(iter(selected))
                    else:
                        continue
            values.setdefault(rule.table, {})[rule.field] = value
        return values

    @property
    def record_fields(self) -> dict[str, CellValue]:
        """Return supported statistic results in the local record vocabulary."""
        return {
            RECORD_ATTRIBUTES[title]: value
            for title, value in self.record_values.get('主表', {}).items()
            if title in RECORD_ATTRIBUTES
        }


def load_entity_stat_rules(
    entity_rules: EntityRules,
    path: Path = ENTITY_STATS_PATH,
) -> EntityStatRules:
    """Load personal statistics and validate every reference to public kinds."""
    try:
        with path.open('rb') as file:
            rules = EntityStatRules.model_validate(tomllib.load(file))
        rules.validate_kinds(entity_rules)
        return rules
    except (OSError, tomllib.TOMLDecodeError, TypeError, ValidationError, ValueError) as error:
        raise ValueError(f'Invalid personal entity statistic rules: {path!r}') from error


@timed_detail
def map_entity_stats(
    map_data: MapData,
    *,
    entity_rules: EntityRules,
    stat_rules: EntityStatRules,
    excluded_entities: AbstractSet[str] = frozenset(),
    everest_room_tags: bool = True,
) -> MapEntityStats:
    """Classify a map, then apply personal statistics after instance exclusions."""
    stat_rules.validate_kinds(entity_rules)
    counts: dict[str, int] = {}
    existing: set[str] = set()
    selected: set[str] = set()
    select_values: dict[str, set[str]] = {}
    instance_ids: dict[str, set[MapEntityID]] = {}
    for entity in classify_map_entities(map_data, rule_set=entity_rules):
        if entity.key in excluded_entities:
            continue
        room = runtime_room_name(entity.room, everest_room_tags=everest_room_tags)
        for name, rule, value in stat_rules.iter_matches(entity.kind, entity_rules):
            match rule.aggregation:
                case EntityStatAggregation.COUNT:
                    counts[name] = counts.get(name, 0) + 1
                    if entity.entity_id is not None:
                        instance_ids.setdefault(name, set()).add(
                            MapEntityID(room, entity.entity_id)
                        )
                case EntityStatAggregation.EXIST:
                    existing.add(name)
                case EntityStatAggregation.SELECT:
                    selected.add(name)
                    if value is not None:
                        select_values.setdefault(name, set()).add(value)
    return MapEntityStats(
        rules=stat_rules,
        counts=counts,
        existing_stats=frozenset(existing),
        selected_stats=frozenset(selected),
        select_values={name: frozenset(values) for name, values in select_values.items()},
        instance_ids={name: frozenset(ids) for name, ids in instance_ids.items()},
        duplicate_instance_ids=_duplicate_instance_ids(
            map_data, everest_room_tags=everest_room_tags
        ),
    )


def _duplicate_instance_ids(
    map_data: MapData, *, everest_room_tags: bool
) -> frozenset[MapEntityID]:
    """Find identities shared by distinct map instances, regardless of rule projections."""
    seen: set[MapEntityID] = set()
    duplicates: set[MapEntityID] = set()
    for instance_id, _, _ in iter_entity_instances(map_data, everest_room_tags=everest_room_tags):
        if instance_id in seen:
            duplicates.add(instance_id)
        seen.add(instance_id)
    return frozenset(duplicates)


def select_value_for_kind(
    kind: str,
    rule: EntityStatRule,
    entity_rules: EntityRules,
) -> str | None:
    """Return the closest configured select value for one classified kind."""
    while entity_rules.kind_is_a(kind, rule.kind):
        if (value := rule.values.get(kind)) is not None:
            return value
        definition = entity_rules.kinds[kind]
        if definition.parent is None:
            return None
        kind = definition.parent
    return None
