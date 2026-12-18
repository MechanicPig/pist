import pytest

from berries.entities.classification import CollectedEntityRuleIssue, CollectedEntityRuleIssueStatus
from berries.entities.rules import EntityKind, EntityRule, EntityRules, EntityRulesForId
from berries.game.map_data import MapData, MapElement
from berries.map_entity_id import MapEntityID
from pist.entities.audit.models import ObservationQuestion, ObservationStatus, VariantObservation
from pist.entities.collected import (
    CollectedEntityRuleMismatch,
    UnreviewedCollectedEntity,
    collected_entity_review_issues,
)


@pytest.mark.parametrize('outcome', ('matched', 'excluded', 'unmatched'))
@pytest.mark.parametrize('audit', ('absent', 'unreviewed', 'berry', 'moonberry', 'excluded'))
def test_collected_entity_review_issues_prioritize_unreviewed_variants(
    outcome: str, audit: str
) -> None:
    map_data = MapData(
        package='Test/Map',
        root=MapElement(
            name='Map',
            attrs={},
            children=(
                MapElement(
                    name='levels',
                    attrs={},
                    children=(
                        MapElement(
                            name='level',
                            attrs={'name': 'room'},
                            children=(
                                MapElement(
                                    name='entities',
                                    attrs={},
                                    children=(
                                        MapElement(
                                            name='Known', attrs={'id': 1, 'moon': True}, children=()
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    rules = EntityRules(
        kinds={'berry': EntityKind(label='Berry')},
        entities={}
        if outcome == 'unmatched'
        else {
            'Known': EntityRulesForId(
                rules=(EntityRule(kind='berry' if outcome == 'matched' else None),)
            )
        },
    )

    audited_kind = None if audit == 'excluded' else audit
    review = (
        audit == 'unreviewed'
        if audit in ('absent', 'unreviewed')
        else VariantObservation(
            ObservationQuestion.ENTITY_CLASSIFICATION,
            ObservationStatus.NOT_COLLECTIBLE
            if audited_kind is None
            else ObservationStatus.CONFIRMED,
            audited_kind,
            '',
            None,
        )
    )
    issues = collected_entity_review_issues(
        map_data,
        frozenset({MapEntityID('room', 1)}),
        rule_set=rules,
        needs_variant_review=lambda _name, _attrs, _meta: review,
    )

    rule_kind = 'berry' if outcome == 'matched' else None
    if audit == 'unreviewed':
        assert issues == (
            UnreviewedCollectedEntity(
                MapEntityID('room', 1), 'Known', {'id': 1, 'moon': True}, raw_room='room'
            ),
        )
    elif (
        isinstance(review, VariantObservation)
        and outcome != 'unmatched'
        and audited_kind != rule_kind
    ):
        assert issues == (
            CollectedEntityRuleMismatch(
                MapEntityID('room', 1),
                'Known',
                {'id': 1, 'moon': True},
                audited_kind,
                rule_kind,
                raw_room='room',
            ),
        )
    elif outcome == 'matched':
        assert issues == ()
    else:
        assert issues == (
            CollectedEntityRuleIssue(
                MapEntityID('room', 1),
                CollectedEntityRuleIssueStatus(outcome),
                'Known',
                {'id': 1, 'moon': True},
                raw_room='room',
            ),
        )


def test_collected_entity_review_issues_loads_reviews_only_for_found_collected_entities() -> None:
    map_data = MapData(
        package='Test/Map',
        root=MapElement(
            name='Map',
            attrs={},
            children=(
                MapElement(
                    name='levels',
                    attrs={},
                    children=(
                        MapElement(
                            name='level',
                            attrs={'name': 'room'},
                            children=(
                                MapElement(
                                    name='entities',
                                    attrs={},
                                    children=(
                                        MapElement(name='Known', attrs={'id': 1}, children=()),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    rules = EntityRules(
        kinds={'berry': EntityKind(label='Berry')},
        entities={'Known': EntityRulesForId(rules=(EntityRule(kind='berry'),))},
    )
    loaded_names: list[frozenset[str]] = []

    issues = collected_entity_review_issues(
        map_data,
        frozenset({MapEntityID('missing-room', 2), MapEntityID('room', 1)}),
        rule_set=rules,
        variant_review_loader=lambda names: loaded_names.append(names) or None,
    )

    assert loaded_names == [frozenset({'Known'})]
    assert issues == (
        CollectedEntityRuleIssue(
            MapEntityID('missing-room', 2), CollectedEntityRuleIssueStatus.NOT_FOUND
        ),
    )


def test_collected_entity_review_issues_rejects_conflicting_review_inputs() -> None:
    with pytest.raises(ValueError):
        collected_entity_review_issues(
            MapData(package='Test/Map', root=MapElement(name='Map', attrs={}, children=())),
            frozenset(),
            rule_set=EntityRules(),
            needs_variant_review=lambda *_args: False,
            variant_review_loader=lambda _names: None,
        )
