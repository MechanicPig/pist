import pytest

from berries.entities.classification import (
    EntityRuleStatus,
    classify_map_entities,
    explain_map_entities,
)
from berries.entities.rules import EntityKind, EntityRule, EntityRules, EntityRulesForId
from berries.game.map_data import MapData, MapElement
lazy from berries.game.map_data import AttrValue


@pytest.mark.parametrize('metadata', ({}, {'HeartIsEnd': False}, {'HeartIsEnd': True}))
def test_explanation_preserves_sources_rules_and_all_outcomes(
    metadata: dict[str, AttrValue],
) -> None:
    elements = (
        MapElement('Berry', {'id': 1, 'moon': True}, ()),
        MapElement('Berry', {'id': 1, 'moon': False}, ()),
        MapElement('Berry', {}, ()),
        MapElement('Berry', {'moon': 1}, ()),
        MapElement('Unknown', {'id': 2}, ()),
        MapElement('Heart', {}, ()),
    )
    room = MapElement(
        'level',
        {'name': 'first'},
        (
            MapElement('entities', {}, elements),
            MapElement('triggers', {}, (MapElement('Berry', {'moon': True}, ()),)),
        ),
    )
    other = MapElement(
        'level',
        {'name': 'second'},
        (MapElement('entities', {}, (MapElement('Unknown', {}, ()),)),),
    )
    data = MapData(
        'Test',
        MapElement(
            'Map',
            {},
            (
                MapElement('meta', {}, (MapElement('mode', metadata, ()),)),
                MapElement('levels', {}, (room, other, MapElement('level', {}, ()))),
            ),
        ),
    )
    matched = EntityRule(kind='berry', when={'moon': True})
    excluded = EntityRule(kind=None, when={'moon': False})
    absent = EntityRule(kind='berry', missing=('moon',))
    heart = EntityRule(kind='heart', meta={'HeartIsEnd': True})
    rule_set = EntityRules(
        kinds={'berry': EntityKind(label='Berry'), 'heart': EntityKind(label='Heart')},
        entities={
            'Berry': EntityRulesForId(rules=(matched, excluded, absent)),
            'Heart': EntityRulesForId(rules=(heart,)),
        },
    )

    results = tuple(explain_map_entities(data, rule_set=rule_set))
    assert [item.room for item in results] == ['first'] * 6 + ['second']
    assert all(item.element is original for item, original in zip(results, elements))
    assert [item.status for item in results] == [
        EntityRuleStatus.MATCHED,
        EntityRuleStatus.EXCLUDED,
        EntityRuleStatus.MATCHED,
        EntityRuleStatus.UNMATCHED,
        EntityRuleStatus.UNMATCHED,
        EntityRuleStatus.MATCHED if metadata.get('HeartIsEnd') else EntityRuleStatus.UNMATCHED,
        EntityRuleStatus.UNMATCHED,
    ]
    assert results[0].rule is matched
    assert results[1].rule is excluded
    assert results[2].rule is absent
    assert results[3].rule is None
    assert results[4].rule is None
    classified = tuple(classify_map_entities(data, rule_set=rule_set))
    assert [(item.room, item.name, item.kind) for item in classified] == [
        (item.room, item.element.name, item.rule.kind)
        for item in results
        if item.status is EntityRuleStatus.MATCHED and item.rule is not None
    ]


def test_empty_map_has_no_explanations() -> None:
    data = MapData('Empty', MapElement('Map', {}, ()))
    assert tuple(explain_map_entities(data, rule_set=EntityRules())) == ()
