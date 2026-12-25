from datetime import UTC, datetime
lazy from pathlib import Path

import pytest
from sheet_factory import make_sheet_fields

from berries.entities.classification import classify_map_entities
from berries.entities.config import (
    load_default_entity_rules,
)
from berries.entities.rules import (
    EntityKind,
    EntityRule,
    EntityRules,
    EntityRulesForId,
)
from berries.game.content import ContentPath
from berries.game.duration import Duration
from berries.game.map_data import MapData, MapElement
from berries.game.maps import VanillaMap
from berries.map_entity_id import MapEntityID
from pist.entity_stats import (
    EntityStatAggregation,
    EntityStatRule,
    EntityStatRules,
    MapEntityStats,
    load_entity_stat_rules,
    map_entity_stats,
)
from pist.records.entities import MapEntityRecordSource
from pist.records.models import MapRecord, MapRecordProgress, map_record_progress
from pist.records.store import RecordStore
from pist.saves import MapStats
from pist.smartsheet.encoding import encode_record_values

SHARED_RULES = load_default_entity_rules()
STAT_RULES = load_entity_stat_rules(SHARED_RULES)


def test_record_matches_saved_berries_but_keeps_raw_route_keys() -> None:
    entities = MapElement(
        'entities',
        {},
        (
            MapElement('strawberry', {'id': 1}, ()),
            MapElement('strawberry', {'id': 2, 'moon': True}, ()),
            MapElement('strawberry', {'id': 3}, ()),
        ),
    )
    room = MapElement('level', {'name': 'lvl_10zb:cp'}, (entities,))
    data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    collected = frozenset({MapEntityID('10zb', 1), MapEntityID('10zb', 2)})
    source = MapEntityRecordSource(data, collected, frozenset({'lvl_10zb:cp:3'}))
    review = source.eval_rules(entity_rules=SHARED_RULES, stat_rules=STAT_RULES)

    assert review.collected_issues == ()
    assert review.stats.count('strawberry') == review.stats.count('moonberry') == 1
    save = MapStats(
        Duration.from_seconds(1), 0, single_run_completed=True, collected_strawberries=collected
    )
    assert (
        map_record_progress(save, review.stats, is_in_progress=False)
        is MapRecordProgress.COMPLETED_ALL_COLLECTIBLES
    )


def test_runtime_id_collision_with_an_unclassified_entity_prevents_full_collection() -> None:
    rooms = tuple(
        MapElement(
            'level',
            {'name': room},
            (MapElement('entities', {}, (MapElement(name, {'id': 1}, ()),)),),
        )
        for room, name in [('lvl_10zb', 'strawberry'), ('10zb:cp', 'unknownEntity')]
    )
    data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, rooms),)))
    stats = map_entity_stats(data, entity_rules=SHARED_RULES, stat_rules=STAT_RULES)
    collected = frozenset({MapEntityID('10zb', 1)})
    assert stats.duplicate_instance_ids == collected
    assert not stats.all_instances_collected('strawberry', collected)


def test_vanilla_record_source_does_not_interpret_everest_room_tags(tmp_path: Path) -> None:
    berry = MapElement('strawberry', {'id': 1}, ())
    room = MapElement('level', {'name': 'lvl_first:cp'}, (MapElement('entities', {}, (berry,)),))
    data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    path = ContentPath('Maps/Test.bin')
    (tmp_path / 'Maps').mkdir()
    data.write(tmp_path / path)
    saved = MapEntityID('first', 1)
    source = MapEntityRecordSource.from_map(VanillaMap(path, tmp_path), frozenset({saved}))
    review = source.eval_rules(entity_rules=SHARED_RULES, stat_rules=STAT_RULES)
    assert review.stats.instance_ids['strawberry'] == {MapEntityID('first:cp', 1)}
    (issue,) = review.collected_issues
    assert issue.collected_id == saved and issue.entity_name is None


@pytest.mark.parametrize(
    ('other_entities', 'all_collected'),
    (
        ((MapElement('strawberry', {'id': 1, 'moon': True}, ()),), False),
        ((MapElement('goldenBerry', {'id': 1}, ()),), False),
        ((MapElement('unknownEntity', {'id': 1}, ()),), False),
        ((MapElement('cassette', {'id': 1}, ()),), False),
        ((MapElement('strawberry', {'id': 1}, ()),), False),
        ((MapElement('strawberry', {'id': 2, 'moon': True}, ()),), True),
        ((MapElement('strawberry', {'id': 2}, ()),), True),
        (
            (
                MapElement('unknownEntity', {'id': 99}, ()),
                MapElement('unknownEntity', {'id': 99}, ()),
            ),
            True,
        ),
    ),
)
def test_completion_rejects_actual_instance_identity_collisions(
    other_entities: tuple[MapElement, ...], all_collected: bool
) -> None:
    entities = MapElement(
        'entities', {}, (MapElement('strawberry', {'id': 1}, ()), *other_entities)
    )
    room = MapElement('level', {'name': 'room'}, (entities,))
    map_data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    stats = map_entity_stats(map_data, entity_rules=SHARED_RULES, stat_rules=STAT_RULES)
    save = MapStats(
        Duration.from_dotnet_ticks(1 * 10_000),
        0,
        single_run_completed=True,
        cassette_collected=True,
        collected_strawberries=frozenset({MapEntityID('room', 1), MapEntityID('room', 2)}),
    )
    expected = (
        MapRecordProgress.COMPLETED_ALL_COLLECTIBLES
        if all_collected
        else MapRecordProgress.COMPLETED_MISSING_COLLECTIBLES
    )
    assert map_record_progress(save, stats, is_in_progress=False) is expected


def test_one_instance_projected_into_multiple_statistics_is_not_a_collision() -> None:
    entities = MapElement('entities', {}, (MapElement('strawberry', {'id': 1}, ()),))
    room = MapElement('level', {'name': 'room'}, (entities,))
    map_data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    rules = EntityStatRules(
        stats={
            **STAT_RULES.stats,
            'another_strawberry': EntityStatRule(
                kind='strawberry',
                aggregation=EntityStatAggregation.COUNT,
                table='test',
                field='another_count',
            ),
        }
    )
    stats = map_entity_stats(map_data, entity_rules=SHARED_RULES, stat_rules=rules)
    collected = frozenset({MapEntityID('room', 1)})
    assert stats.count('strawberry') == stats.count('another_strawberry') == 1
    assert stats.all_instances_collected('strawberry', collected)
    assert stats.all_instances_collected('another_strawberry', collected)
    save = MapStats(
        Duration.from_dotnet_ticks(1 * 10_000),
        0,
        single_run_completed=True,
        collected_strawberries=collected,
    )
    assert (
        map_record_progress(save, stats, is_in_progress=False)
        is MapRecordProgress.COMPLETED_ALL_COLLECTIBLES
    )


def test_same_editor_id_in_different_rooms_is_not_a_collision() -> None:
    entities = MapElement('entities', {}, (MapElement('strawberry', {'id': 1}, ()),))
    rooms = tuple(MapElement('level', {'name': name}, (entities,)) for name in ('first', 'second'))
    map_data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, rooms),)))
    stats = map_entity_stats(map_data, entity_rules=SHARED_RULES, stat_rules=STAT_RULES)
    collected = frozenset({MapEntityID('first', 1), MapEntityID('second', 1)})
    assert stats.count('strawberry') == 2
    assert stats.all_instances_collected('strawberry', collected)


def test_entity_record_values_include_absent_count_and_existence_kinds() -> None:
    stats = MapEntityStats(
        rules=EntityStatRules(
            stats={
                'strawberry': EntityStatRule(
                    kind='strawberry',
                    aggregation=EntityStatAggregation.COUNT,
                    table='主表',
                    field='红草莓数',
                ),
                'cassette': EntityStatRule(
                    kind='cassette',
                    aggregation=EntityStatAggregation.EXIST,
                    table='主表',
                    field='磁带',
                ),
            }
        )
    )

    assert stats.record_values == {'主表': {'红草莓数': 0, '磁带': False}}


@pytest.mark.parametrize('aggregation', (EntityStatAggregation.COUNT, EntityStatAggregation.EXIST))
def test_absent_value_only_applies_to_select_statistics(aggregation: EntityStatAggregation) -> None:
    with pytest.raises(ValueError, match='Only a select statistic'):
        EntityStatRule(
            kind='heart', aggregation=aggregation, table='主表', field='水晶之心', absent_value='无'
        )


@pytest.mark.parametrize('case', ('absent', 'known', 'unmapped', 'conflict'))
def test_heart_absence_is_distinct_from_unresolved_or_conflicting_values(case: str) -> None:
    rules = SHARED_RULES.with_rule('testEndHeart', 'end_level_heart', {}).with_rule(
        'testExtraHeart', 'keep_going_heart', {}
    )
    entities = {
        'absent': (),
        'known': (MapElement('testEndHeart', {}, ()),),
        'unmapped': (MapElement('testEndHeart', {}, ()),),
        'conflict': (
            MapElement('testEndHeart', {}, ()),
            MapElement('testExtraHeart', {}, ()),
        ),
    }[case]
    room = MapElement('level', {'name': 'room'}, (MapElement('entities', {}, entities),))
    map_data = MapData('Test', MapElement('Map', {}, (MapElement('levels', {}, (room,)),)))
    stat_rules = STAT_RULES
    if case == 'unmapped':
        heart = STAT_RULES.stats['heart'].model_copy(
            update={'values': {'keep_going_heart': '额外收集'}}
        )
        stat_rules = EntityStatRules(stats={**STAT_RULES.stats, 'heart': heart})
    stats = map_entity_stats(map_data, entity_rules=rules, stat_rules=stat_rules)
    if case in ('absent', 'known'):
        expected = '无' if case == 'absent' else '通关收集'
        assert stats.record_values['主表']['水晶之心'] == expected
        assert stats.record_fields['heart'] == expected
        assert stats.has_stat('heart') is (case == 'known')
    else:
        assert stats.has_stat('heart')
        assert '水晶之心' not in stats.record_values['主表']
        assert 'heart' not in stats.record_fields
    assert bool(stats.select_conflicts) is (case == 'conflict')


def test_select_statistic_without_absent_value_keeps_missing_field() -> None:
    heart = STAT_RULES.stats['heart'].model_copy(update={'absent_value': None})
    stats = MapEntityStats(rules=EntityStatRules(stats={'heart': heart}))
    assert stats.record_values == {}


def test_map_entity_stats_reads_supplied_mapping_and_defaults_to_empty() -> None:
    counts = {'berries': 1}
    stats = MapEntityStats(counts=counts)
    assert stats.count('berries') == 1
    counts['berries'] = 2
    assert stats.count('berries') == 2
    assert MapEntityStats().count('berries') == 0


def test_absent_heart_survives_local_save_and_sheet_encoding(tmp_path: Path) -> None:
    map_data = MapData('Test', MapElement('Map', {}, ()))
    stats = map_entity_stats(map_data, entity_rules=SHARED_RULES, stat_rules=STAT_RULES)
    record = MapRecord.model_validate(
        {'created_at': datetime.now(UTC), 'map_name': 'Map', **stats.record_fields}
    )
    store = RecordStore(tmp_path / 'records.sqlite3')
    saved = store.load(store.save(record))
    assert saved.heart == '无'
    assert encode_record_values(saved, make_sheet_fields(('水晶之心', 17))) == {
        '水晶之心': [{'text': '无'}]
    }


def test_personal_stat_rules_reject_removed_public_kind(tmp_path: Path) -> None:
    path = tmp_path / 'stats.toml'
    path.write_text(
        """
[stats.missing]
kind = 'removed_kind'
aggregation = 'count'
table = 'main'
field = 'count'
""".strip(),
        encoding='utf-8',
    )

    with pytest.raises(ValueError, match='Invalid personal entity statistic rules'):
        load_entity_stat_rules(SHARED_RULES, path)


def test_personal_stat_rules_reject_duplicate_record_target() -> None:
    with pytest.raises(ValueError, match='configured by both'):
        EntityStatRules(
            stats={
                'first': EntityStatRule(
                    kind='strawberry',
                    aggregation=EntityStatAggregation.COUNT,
                    table='main',
                    field='value',
                ),
                'second': EntityStatRule(
                    kind='cassette',
                    aggregation=EntityStatAggregation.EXIST,
                    table='main',
                    field='value',
                ),
            }
        )


def test_personal_select_values_must_remain_inside_stat_kind_subtree() -> None:
    rules = EntityStatRules(
        stats={
            'heart': EntityStatRule(
                kind='heart',
                aggregation=EntityStatAggregation.SELECT,
                table='main',
                field='heart',
                values={'cassette': 'invalid'},
            )
        }
    )

    with pytest.raises(ValueError, match=r'outside the .* subtree'):
        rules.validate_kinds(SHARED_RULES)


def test_map_entities_classifies_configured_entities_with_sources() -> None:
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
                            attrs={'name': 'first_room'},
                            children=(
                                MapElement(
                                    name='entities',
                                    attrs={},
                                    children=(
                                        MapElement(
                                            name='strawberry',
                                            attrs={'id': 1, 'x': 8, 'y': 16},
                                            children=(),
                                        ),
                                        MapElement(
                                            name='strawberry',
                                            attrs={'id': 2, 'x': 16, 'y': 24, 'moon': True},
                                            children=(),
                                        ),
                                        MapElement(
                                            name='goldenBerry',
                                            attrs={'id': 3, 'x': 24, 'y': 32},
                                            children=(),
                                        ),
                                        MapElement(
                                            name='CollabUtils2/SilverBerry',
                                            attrs={'id': 4, 'x': 32, 'y': 40},
                                            children=(),
                                        ),
                                        MapElement(
                                            name='cassette',
                                            attrs={'id': 5, 'x': 40, 'y': 48},
                                            children=(),
                                        ),
                                        MapElement(
                                            name='ArphimigonHelper/HeartGem',
                                            attrs={'id': 6, 'x': 48, 'y': 56, 'endLevel': True},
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

    entities = tuple(classify_map_entities(map_data, rule_set=SHARED_RULES))
    stats = map_entity_stats(
        map_data,
        entity_rules=SHARED_RULES,
        stat_rules=STAT_RULES,
    )

    assert stats.count('strawberry') == 1
    assert stats.count('moonberry') == 1
    assert stats.instance_ids == {
        'strawberry': frozenset({MapEntityID('first_room', 1)}),
        'moonberry': frozenset({MapEntityID('first_room', 2)}),
    }
    assert [entity.entity_id for entity in entities if entity.kind == 'goldenberry'] == [3]
    assert [entity.room for entity in entities if entity.kind == 'silverberry'] == ['first_room']
    assert stats.exists('cassette')
    assert stats.has_stat('heart')
    assert stats.record_values == {
        '主表': {'红草莓数': 1, '月莓数': 1, '磁带': True, '水晶之心': '通关收集'}
    }


def test_map_entities_marks_ambiguous_heart_outcomes_for_review() -> None:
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
                                            name='heartGem',
                                            attrs={'endLevel': True},
                                            children=(),
                                        ),
                                        MapElement(
                                            name='heartGem',
                                            attrs={'endLevel': False},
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

    rules = SHARED_RULES.with_rule('heartGem', 'end_level_heart', {'endLevel': True}).with_rule(
        'heartGem', 'keep_going_heart', {'endLevel': False}
    )
    stats = map_entity_stats(map_data, entity_rules=rules, stat_rules=STAT_RULES)

    assert 'heart' in stats.selected_stats
    assert '水晶之心' not in stats.record_values['主表']
    assert stats.select_conflicts[0].rule.field == '水晶之心'
    assert stats.select_conflicts[0].values == frozenset({'通关收集', '额外收集'})


def test_unstatistical_entity_remains_available_to_map_preview() -> None:
    rules = EntityRules(
        kinds={'strawberry_seed': EntityKind(label='草莓籽', sprite='strawberry-seed.png')},
        entities={'strawberrySeed': EntityRulesForId(rules=(EntityRule(kind='strawberry_seed'),))},
    )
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
                                            name='strawberrySeed',
                                            attrs={'x': 8, 'y': 16},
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

    entities = classify_map_entities(map_data, rule_set=rules)

    assert [(entity.kind, entity.sprite) for entity in entities] == [
        ('strawberry_seed', 'strawberry-seed.png')
    ]
    stats = map_entity_stats(
        map_data,
        entity_rules=rules,
        stat_rules=EntityStatRules(),
    )
    assert stats.count('strawberry') == 0
    assert stats.count('moonberry') == 0
