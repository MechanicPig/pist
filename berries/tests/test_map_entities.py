from berries.entities.classification import classify_map_entities
from berries.entities.rules import (
    EntityKind,
    EntityRule,
    EntityRules,
    EntityRulesForId,
)
from berries.game.map_data import MapData, MapElement


def test_map_entities_passes_map_metadata_to_rules() -> None:
    rules = EntityRules(
        kinds={'heart': EntityKind(label='Heart')},
        entities={
            'Test/Heart': EntityRulesForId(
                rules=(EntityRule(kind='heart', meta={'HeartIsEnd': True}),)
            )
        },
    )
    map_data = MapData(
        package='Test/Map',
        root=MapElement(
            name='Map',
            attrs={},
            children=(
                MapElement(
                    name='meta',
                    attrs={'TitleBaseColor': 'ffffff'},
                    children=(MapElement(name='mode', attrs={'HeartIsEnd': True}, children=()),),
                ),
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
                                        MapElement(name='Test/Heart', attrs={}, children=()),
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

    assert [entity.name for entity in entities] == ['Test/Heart']
