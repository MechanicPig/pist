"""Public pickup-rule checks do not depend on application review evidence."""

import pytest

from berries.entities.classification import (
    CollectedEntityRuleIssue,
    CollectedEntityRuleIssueStatus,
    check_collected_entity_rules,
    collected_entity_rule_issues,
)
from berries.entities.rules import EntityKind, EntityRule, EntityRules, EntityRulesForId
from berries.game.map_data import MapData, MapElement
from berries.map_entity_id import MapEntityID
lazy from berries.game.map_data import AttrValue


@pytest.mark.parametrize(
    ('raw_room', 'saved_room'),
    [('lvl_10zb', '10zb'), ('lvl_first:cp:nsf', 'first'), ('lvl_lvl_x', 'lvl_x'), ('s1b', 's1b')],
)
def test_pickups_use_runtime_room_names_only_on_the_map_side(
    raw_room: str, saved_room: str
) -> None:
    berry = MapElement('Berry', {'id': 1}, ())
    room = MapElement('level', {'name': raw_room}, (MapElement('entities', {}, (berry,)),))
    data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    collected_id = MapEntityID(saved_room, 1)
    other = MapEntityID('lvl_' + saved_room, 1)
    collected = {collected_id, other}
    rules = EntityRules()

    checks = {
        check.collected_id: check
        for check in check_collected_entity_rules(data, collected, rule_set=rules)
    }
    assert checks[collected_id].entity is berry
    assert checks[collected_id].raw_room == raw_room
    assert checks[other].entity is None
    assert checks[other].raw_room is None
    assert room.attrs['name'] == raw_room
    if ':' in raw_room:
        (issue,) = collected_entity_rule_issues(
            data, {collected_id}, rule_set=rules, everest_room_tags=False
        )
        assert issue.status is CollectedEntityRuleIssueStatus.NOT_FOUND


def test_collected_entity_rule_issues_distinguish_unmatched_excluded_and_missing() -> None:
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
                                        MapElement(name='Excluded', attrs={'id': 2}, children=()),
                                        MapElement(
                                            name='Unknown',
                                            attrs={'id': 3, 'moon': True},
                                            children=(),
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
        entities={
            'Known': EntityRulesForId(rules=(EntityRule(kind='berry'),)),
            'Excluded': EntityRulesForId(rules=(EntityRule(kind=None),)),
        },
    )

    issues = collected_entity_rule_issues(
        map_data,
        frozenset(
            {
                MapEntityID('room', 1),
                MapEntityID('room', 2),
                MapEntityID('room', 3),
                MapEntityID('removed-room', 4),
            }
        ),
        rule_set=rules,
    )

    assert [(issue.collected_id, issue.status, issue.entity_name) for issue in issues] == [
        (MapEntityID('removed-room', 4), CollectedEntityRuleIssueStatus.NOT_FOUND, None),
        (MapEntityID('room', 2), CollectedEntityRuleIssueStatus.EXCLUDED, 'Excluded'),
        (MapEntityID('room', 3), CollectedEntityRuleIssueStatus.UNMATCHED, 'Unknown'),
    ]
    assert issues[-1].attrs == {'id': 3, 'moon': True}


@pytest.mark.parametrize('outcome', ('matched', 'excluded', 'unmatched'))
def test_collected_checks_keep_facts_and_return_detached_issues(outcome: str) -> None:
    entity = MapElement('Berry', {'id': 1, 'moon': True}, ())
    room = MapElement('level', {'name': 'room'}, (MapElement('entities', {}, (entity,)),))
    metadata: dict[str, AttrValue] = {'HeartIsEnd': True}
    map_data = MapData(
        'Test',
        MapElement(
            'Map',
            {},
            (
                MapElement('levels', {}, (room,)),
                MapElement('meta', {}, (MapElement('mode', metadata, ()),)),
            ),
        ),
    )
    rule = EntityRule(kind='berry' if outcome == 'matched' else None, meta=metadata)
    rules = EntityRules(
        kinds={'berry': EntityKind(label='Berry')},
        entities={} if outcome == 'unmatched' else {'Berry': EntityRulesForId(rules=(rule,))},
    )
    collected = frozenset({MapEntityID('room', 1)})
    (check,) = check_collected_entity_rules(map_data, collected, rule_set=rules)
    assert check.entity is entity
    assert check.meta is metadata
    assert check.rule is (None if outcome == 'unmatched' else rule)
    if outcome == 'matched':
        assert check.issue is None
        assert collected_entity_rule_issues(map_data, collected, rule_set=rules) == ()
    else:
        issue = check.issue
        assert issue == CollectedEntityRuleIssue(
            MapEntityID('room', 1),
            CollectedEntityRuleIssueStatus(outcome),
            'Berry',
            {'id': 1, 'moon': True},
            metadata,
            raw_room='room',
        )
        assert collected_entity_rule_issues(map_data, collected, rule_set=rules) == (issue,)
        assert issue is not None and issue.attrs is not None and issue.meta is not None
        issue.attrs['moon'] = False
        issue.meta['HeartIsEnd'] = False
        assert entity.attrs['moon'] is True
        assert metadata['HeartIsEnd'] is True
