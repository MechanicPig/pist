"""Build personal record statistics from public map classification results."""

from dataclasses import dataclass
lazy from typing import Self

from berries.game import map_data
from berries.game.maps import VanillaMap
from pist import entity_stats
from pist.entities import collected as collected_entities, config
from pist.timing import observe_map_decode
lazy from berries.entities import rules
lazy from berries.game.map_data import MapData
lazy from berries.game.maps import Map
lazy from berries.map_entity_id import MapEntityID
lazy from pist.routes.models import MapRoute
lazy from pist.types import CellValue

from .fields import RECORD_ATTRIBUTES


def record_fields(
    stats: entity_stats.MapEntityStats, route: MapRoute | None
) -> dict[str, CellValue | None]:
    """Include explicit clears for statistics that have no determined select value."""
    fields: dict[str, CellValue | None] = dict(stats.record_fields)
    for rule in stats.rules.stats.values():
        if rule.table == '主表' and rule.field in RECORD_ATTRIBUTES:
            fields.setdefault(RECORD_ATTRIBUTES[rule.field], None)
    if route is not None:
        fields['n_main_rooms'] = route.room_count or None
    return fields


@dataclass(frozen=True)
class MapEntityRecordReview:
    """One decoded map's personal summaries and saved-pickup rule issues."""

    stats: entity_stats.MapEntityStats
    collected_issues: tuple[collected_entities.CollectedEntityReviewIssue, ...]
    source: MapEntityRecordSource
    entity_rules: rules.EntityRules

    def stats_for(self, route: MapRoute) -> entity_stats.MapEntityStats:
        """Recount a draft with the reviewed rules, without repeating the save audit."""
        if route.excluded_entities == self.source.excluded_entities:
            return self.stats
        return entity_stats.map_entity_stats(
            self.source.map_data,
            entity_rules=self.entity_rules,
            stat_rules=self.stats.rules,
            excluded_entities=route.excluded_entities,
            everest_room_tags=self.source.everest_room_tags,
        )


@dataclass(frozen=True)
class MapEntityRecordSource:
    """One decoded map and stable inputs for repeated rule evaluations."""

    map_data: MapData
    collected: frozenset[MapEntityID]
    excluded_entities: frozenset[str] = frozenset()
    everest_room_tags: bool = True

    @classmethod
    def from_map(
        cls,
        map_file: Map,
        collected: frozenset[MapEntityID],
        *,
        excluded_entities: frozenset[str] = frozenset(),
    ) -> Self:
        """Read one active map once, retaining inputs needed for rule refreshes."""
        return cls(
            map_data.load_map_data(map_file, observe_decode=observe_map_decode),
            collected,
            excluded_entities,
            everest_room_tags=not isinstance(map_file, VanillaMap),
        )

    def eval_rules(
        self,
        *,
        entity_rules: rules.EntityRules | None = None,
        stat_rules: entity_stats.EntityStatRules | None = None,
        needs_variant_review: collected_entities.VariantReview | None = None,
        variant_review_loader: collected_entities.VariantReviewLoader | None = None,
    ) -> MapEntityRecordReview:
        """Return personal statistics and collected-entity issues under the given rules.

        Missing rules are loaded from the packaged and user-local rule files.
        Each call returns new results without changing this source.
        """
        if needs_variant_review is not None and variant_review_loader is not None:
            raise ValueError('Specify either a variant review checker or loader, not both.')
        current_entity_rules = (
            config.load_entity_rule_layers() if entity_rules is None else entity_rules
        )
        current_stat_rules = (
            entity_stats.load_entity_stat_rules(current_entity_rules)
            if stat_rules is None
            else stat_rules
        )
        return MapEntityRecordReview(
            source=self,
            entity_rules=current_entity_rules,
            stats=entity_stats.map_entity_stats(
                self.map_data,
                excluded_entities=self.excluded_entities,
                entity_rules=current_entity_rules,
                stat_rules=current_stat_rules,
                everest_room_tags=self.everest_room_tags,
            ),
            collected_issues=collected_entities.collected_entity_review_issues(
                self.map_data,
                self.collected,
                rule_set=current_entity_rules,
                everest_room_tags=self.everest_room_tags,
                needs_variant_review=needs_variant_review,
                variant_review_loader=variant_review_loader,
            ),
        )
