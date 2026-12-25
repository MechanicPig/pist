"""Check saved pickups against classification rules and Pist's human-review evidence."""

from dataclasses import dataclass
lazy from collections.abc import Callable, Mapping, Set as AbstractSet

from berries.entities import classification
lazy from berries.entities.rules import EntityRules
lazy from berries.game.map_data import AttrValue, MapData
lazy from berries.map_entity_id import MapEntityID

from .audit.models import VariantObservation

type VariantReview = Callable[
    [str, Mapping[str, AttrValue], Mapping[str, AttrValue]], VariantObservation | bool
]
type VariantReviewLoader = Callable[[frozenset[str]], VariantReview | None]


@dataclass(frozen=True, slots=True)
class UnreviewedCollectedEntity:
    """An encountered pickup whose exact variant still needs human review."""

    collected_id: MapEntityID
    entity_name: str
    attrs: dict[str, AttrValue]
    meta: dict[str, AttrValue] | None = None
    raw_room: str | None = None


@dataclass(frozen=True, slots=True)
class CollectedEntityRuleMismatch:
    """A confirmed pickup classification differs from the active rule."""

    collected_id: MapEntityID
    entity_name: str
    attrs: dict[str, AttrValue]
    confirmed_kind: str | None
    rule_kind: str | None
    meta: dict[str, AttrValue] | None = None
    raw_room: str | None = None


type CollectedEntityReviewIssue = (
    classification.CollectedEntityRuleIssue
    | UnreviewedCollectedEntity
    | CollectedEntityRuleMismatch
)


def collected_entity_review_issues(
    map_data: MapData,
    collected: AbstractSet[MapEntityID],
    *,
    rule_set: EntityRules,
    everest_room_tags: bool = True,
    needs_variant_review: VariantReview | None = None,
    variant_review_loader: VariantReviewLoader | None = None,
) -> tuple[CollectedEntityReviewIssue, ...]:
    """Combine pickup-rule issues with pending reviews and classification mismatches.

    Native saves only identify strawberry-style pickups as ``room:id``.  A missing
    map entity usually means the map was updated since the save was written, while
    a matched ``kind = null`` rule contradicts the game's collection record.
    Public issues are returned unchanged; an unreviewed variant takes precedence
    over the same pickup's rule result and has its own application-owned type.
    """
    if needs_variant_review is not None and variant_review_loader is not None:
        raise ValueError('Specify either a variant review checker or loader, not both.')
    checks = classification.check_collected_entity_rules(
        map_data, collected, rule_set=rule_set, everest_room_tags=everest_room_tags
    )
    if variant_review_loader is not None and (
        names := frozenset(check.entity.name for check in checks if check.entity is not None)
    ):
        needs_variant_review = variant_review_loader(names)
    issues: list[CollectedEntityReviewIssue] = []
    for check in checks:
        entity = check.entity
        outcome = (
            needs_variant_review(entity.name, entity.attrs, check.meta)
            if entity is not None and needs_variant_review is not None
            else False
        )
        if entity is not None and outcome is True:
            issues.append(
                UnreviewedCollectedEntity(
                    check.collected_id,
                    entity.name,
                    dict(entity.attrs),
                    dict(check.meta) or None,
                    check.raw_room,
                )
            )
        elif (
            entity is not None
            and isinstance(outcome, VariantObservation)
            and check.rule is not None
            and check.rule.kind != outcome.kind
        ):
            issues.append(
                CollectedEntityRuleMismatch(
                    check.collected_id,
                    entity.name,
                    dict(entity.attrs),
                    outcome.kind,
                    check.rule.kind,
                    dict(check.meta) or None,
                    check.raw_room,
                )
            )
        elif (issue := check.issue) is not None:
            issues.append(issue)
    return tuple(issues)
