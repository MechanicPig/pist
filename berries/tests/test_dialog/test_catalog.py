from pathlib import Path

import pytest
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


def test_frozen_dialog_keeps_pydantic_serialization() -> None:
    adapter = TypeAdapter[dialog.FrozenDialog](dialog.FrozenDialog)
    entries = adapter.validate_python({'Title': 'Hello'})
    assert isinstance(entries, FrozenCaseFoldDict)
    assert entries['TITLE'] == 'Hello'
    assert adapter.dump_json(entries) == b'{"title":"Hello"}'


def test_merged_catalog_preserves_first_language_order_and_last_definition() -> None:
    first = dialog.Catalog.from_raw({'ja': {}, 'en': {'TITLE': 'First'}})
    second = dialog.Catalog.from_raw({'en': {'TITLE': 'Second'}, 'fr': {}})
    merged = dialog.Catalog.merge(iter((first, second)))
    assert list(merged) == ['ja', 'en', 'fr']
    merged.preload(languages=['en'])
    assert merged['en']['TITLE'] == 'Second'


def test_catalog_discovers_languages_without_reading_and_retries_failed_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    english = tmp_path / 'English.txt'
    french = tmp_path / 'French.txt'
    english.write_bytes(b'TITLE=Hello')
    french.write_bytes(b'TITLE=\xff')
    reads: list[str] = []
    original = Path.read_bytes

    def read(path: Path) -> bytes:
        reads.append(path.name)
        return original(path)

    monkeypatch.setattr(Path, 'read_bytes', read)
    catalog = dialog.Catalog([english, french])
    assert list(catalog) == ['en', 'fr']
    assert len(catalog) == 2 and 'fr' in catalog
    assert catalog.get('ja') is None
    catalog.preload([])
    assert reads == []
    assert catalog['en']['title'] == 'Hello'
    assert catalog['en'] is catalog['en']
    assert isinstance(catalog['en'], FrozenCaseFoldDict)
    assert reads == ['English.txt']
    with pytest.raises(dialog.DialogReadError) as caught:
        catalog['fr']
    assert caught.value.path == french
    assert isinstance(caught.value.__cause__, UnicodeDecodeError)
    french.write_text('TITLE=Bonjour', encoding='utf-8')
    catalog.preload()
    assert catalog['fr']['title'] == 'Bonjour'
    assert reads == ['English.txt', 'French.txt', 'French.txt']


def test_merge_reuses_raw_files_but_resolves_against_each_catalog(tmp_path: Path) -> None:
    file = tmp_path / 'English.txt'
    file.write_text('TITLE={+NAME}\nNAME=First\nEMPTY=', encoding='utf-8')
    first = dialog.Catalog([file])
    assert first['en']['TITLE'] == 'First'
    file.write_text('TITLE=Changed', encoding='utf-8')
    override = {'en': {'name': 'Second{n}Line', 'REF': '{+TITLE}'}}
    second = dialog.Catalog.from_raw(override)
    combined = dialog.Catalog.merge([first, second])
    override['en']['name'] = 'Mutated'
    assert second['en']['ref'] == '[XXX]'
    assert combined['en']['REF'] == 'Second\nLine'
    assert combined['en']['EMPTY'] == ''
    assert first['en']['TITLE'] == 'First'
    assert second['en']['REF'] == '[XXX]'
    assert dialog.Catalog.merge([combined, first])['en']['REF'] == 'First'


def test_language_evaluation_preserves_cycle_order_and_eager_file_overrides(tmp_path: Path) -> None:
    files = [tmp_path / name / 'English.txt' for name in ('first', 'last')]
    for path, text in zip(files, ('A={+B}a\nB=old', 'b={+A}b')):
        path.parent.mkdir()
        path.write_text(text, encoding='utf-8')
    expected = dialog.load_files(files)['en']
    for key in ('a', 'b'):
        catalog = dialog.Catalog.merge(dialog.Catalog([path]) for path in files)
        assert catalog['en'][key] == expected[key]
        assert dict(catalog['en']) == dict(expected) == {'a': '[XXX]ba', 'b': '[XXX]b'}


def test_catalog_and_load_files_accept_named_bytes_without_path_methods() -> None:
    class File:
        name = 'English.txt'

        def read_bytes(self) -> bytes:
            return b'NAME=Source\nTITLE={+NAME}'

    assert dialog.Catalog([File()])['en']['TITLE'] == 'Source'
    assert dialog.load_files([File()], mode='raw')['en']['TITLE'] == '{+NAME}'
