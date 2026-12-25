"""Trace raw definitions without treating inactive text as part of the language."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

import berries.filesystem as fs
from berries.cli import main
from berries.game import dialog
from berries.game.campaigns import CampaignCatalog
from berries.game.dialog_sources import trace_dialog
from berries.game.mods import LocalMod, ModManager, ModScanner
lazy from berries.game.mods.local import ModReader


@pytest.fixture
def game(tmp_path: Path) -> Path:
    vanilla = tmp_path / 'Content/Dialog'
    vanilla.mkdir(parents=True)
    (vanilla / 'English.txt').write_bytes(b'# head\r\nTitle= Vanilla\nRef={+Title}')
    mods = tmp_path / 'Mods'
    mods.mkdir()
    for name, required, text in (
        ('A', 'B', 'title= {+Alias}\n'),
        ('B', '', 'TITLE= {+Alias}\nAlias= B\n'),
        ('C', 'Missing', 'Title= blocked\nAlias= wrong\n'),
        ('D', '', 'Title= disabled\nAlias= wrong\nOnlyDisabled= hidden\n'),
    ):
        manifest = f'- Name: {name}\n'
        if required:
            manifest += f'  Dependencies: [{{Name: {required}}}]\n'
        with ZipFile(mods / f'{name}.zip', 'w') as archive:
            archive.writestr('everest.yaml', manifest)
            archive.writestr('Dialog/English.txt', text)
            archive.writestr('Dialog/French.txt', b'\xff')
    last = mods / 'Z' / 'Dialog'
    last.mkdir(parents=True)
    (last / 'English.txt').write_bytes(b'Alias= final\n')
    (mods / 'blacklist.txt').write_text('D.zip\n', encoding='utf-8')
    return tmp_path


def test_trace_uses_crawl_order_and_evaluates_after_the_last_source(game: Path) -> None:
    result = trace_dialog(game, 'tItLe', include_disabled=True)
    assert [(d.mod.filename if d.mod else None, d.state, d.order) for d in result.definitions] == [
        (None, 'overridden', 0),
        ('B.zip', 'overridden', 1),
        ('A.zip', 'effective', 2),
        ('D.zip', 'disabled', None),
        ('C.zip', 'unloaded', None),
    ]
    base, first, winner = result.definitions[:3]
    assert base.path == game / 'Content/Dialog/English.txt' and base.line == 2
    assert first.raw == winner.raw == ' {+Alias}'
    assert winner.key == 'title' and winner.line == 1
    assert isinstance(winner.path, fs.CompositePath)
    assert winner.path.inner.as_posix() == 'Dialog/English.txt'
    assert winner.path.outer == game / 'Mods/A.zip'
    catalog = CampaignCatalog.from_game_dir(game, dialog_languages=['en'])
    assert result.value == catalog.dialogs['en']['title'] == 'final'
    assert trace_dialog(game, 'REF').value == 'final'
    assert trace_dialog(game, 'OnlyDisabled').definitions == []
    inactive = trace_dialog(game, 'OnlyDisabled', include_disabled=True)
    assert inactive.value is None and inactive.definitions[0].state == 'disabled'


def test_trace_respects_selection_and_does_not_reopen_a_mod(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = ModManager.from_game_dir(game)
    selection = manager.disable('A.zip').selection
    opened: list[str] = []
    orig = LocalMod.open

    def counted(mod: LocalMod) -> ModReader:
        opened.append(mod.filename)
        return orig(mod)

    monkeypatch.setattr(LocalMod, 'open', counted)
    result = trace_dialog(game, 'Title', selection=selection)
    assert [d.key for d in result.definitions if d.state == 'effective'] == ['TITLE']
    assert opened == ['B.zip', 'C.zip', 'Z']
    assert (game / 'Mods/blacklist.txt').read_text(encoding='utf-8') == 'D.zip\n'


def test_trace_keeps_repeated_keys_line_numbers_and_empty_values(tmp_path: Path) -> None:
    root = tmp_path / 'Content/Dialog'
    root.mkdir(parents=True)
    (root / 'English.txt').write_bytes(
        b'\xef\xbb\xbfLANGUAGE=English\r\n  KEY= one\r\n# text\rnext\nKey=\n'
    )
    trace = trace_dialog(tmp_path, 'key')
    assert [(d.key, d.line, d.raw, d.state) for d in trace.definitions] == [
        ('KEY', 2, ' one\nnext', 'overridden'),
        ('Key', 5, '', 'effective'),
    ]
    assert trace.value == ''
    assert trace_dialog(tmp_path, 'language').value is None
    assert trace_dialog(tmp_path, 'KEY', lang='zh-cn').value is None
    with pytest.raises(ValueError, match='language'):
        trace_dialog(tmp_path, 'KEY', lang='zz')


def test_read_errors_keep_path_and_skip_disabled_by_default(game: Path) -> None:
    (game / 'Mods/D.zip').write_bytes(b'broken')
    assert trace_dialog(game, 'Title').value == 'final'
    with pytest.raises(dialog.DialogReadError) as caught:
        trace_dialog(game, 'Title', lang='fr')
    assert str(caught.value.path).endswith('A.zip!/Dialog/French.txt')
    assert isinstance(caught.value.__cause__, UnicodeDecodeError)


def test_read_callback_failure_closes_the_reader(game: Path) -> None:
    readers: list[ModReader] = []

    def fail(reader: ModReader) -> None:
        readers.append(reader)
        raise ValueError('stop')

    with pytest.raises(ValueError, match='stop'):
        list(ModScanner(game).iter_mod_data(fail))
    root = readers[0].root
    assert isinstance(root, fs.ZipPath) and root.fs.archive.fp is None


@pytest.mark.usefixtures('isolated_cli')
def test_dialog_definitions_cli_uses_defaults_and_preserves_json(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(['config', 'set', '-g', str(game), '--lang', 'zh-cn', '--output', 'json']) == 0
    capsys.readouterr()
    query = ['dialog', 'definitions', 'Title']
    assert main(query) == 0
    assert json.loads(capsys.readouterr().out) == {
        'key': 'Title',
        'lang': 'zh-cn',
        'value': None,
        'definitions': [],
    }
    assert main([*query, '--lang', 'en', '--include-disabled']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['value'] == 'final'
    assert [d['mod'] for d in report['definitions'] if d['state'] == 'effective'] == ['A.zip']
    assert any(d['state'] == 'disabled' for d in report['definitions'])
    assert main([*query, '--lang', 'en', '--no-json']) == 0
    output = capsys.readouterr().out
    assert 'A.zip!/Dialog/English.txt' in output and 'effective' in output
