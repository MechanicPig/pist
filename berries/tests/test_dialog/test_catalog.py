from collex import FrozenCaseFoldDict
from pydantic import TypeAdapter

from berries.game import dialog


def test_merge_preserves_sources_and_applies_case_insensitive_overrides() -> None:
    base = {'en': {'TITLE': 'Base', 'base_only': 'Kept'}}
    first = {'en': {'title': 'First'}, 'ja': {'TITLE': 'Japanese'}}
    last = {'en': {'Title': 'Last'}}
    merged = dialog.merge(iter((first, last)), base=base)
    assert merged['en']['TITLE'] == 'Last'
    assert merged['en']['base_only'] == 'Kept'
    assert merged['ja']['title'] == 'Japanese'
    merged['en']['base_only'] = 'Changed'
    assert base['en']['base_only'] == 'Kept'
    assert first['en']['title'] == 'First'
    assert last['en']['Title'] == 'Last'
    assert dialog.merge(()) == {}


def test_frozen_catalog_keeps_pydantic_serialization() -> None:
    adapter = TypeAdapter[dialog.FrozenCatalog](dialog.FrozenCatalog)
    catalog = adapter.validate_python({'en': {'Title': 'Hello'}})
    assert isinstance(catalog, frozendict)
    assert isinstance(catalog['en'], FrozenCaseFoldDict)
    assert catalog['en']['TITLE'] == 'Hello'
    assert adapter.dump_json(catalog) == b'{"en":{"title":"Hello"}}'
