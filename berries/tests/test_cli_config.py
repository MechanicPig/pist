"""Berries CLI defaults are isolated by project and validated before use."""

import json
from pathlib import Path

import pytest

from berries import cli
from berries.cli import main
from berries.cli.app import app
from berries.game.version import Version

pytestmark = pytest.mark.usefixtures('isolated_cli')


def test_only_main_is_exposed_as_a_cli_entry_point() -> None:
    assert not callable(getattr(cli, 'app', None))


def test_loaded_gaps_use_the_same_engine_versions_as_inspect(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = tmp_path / 'Mods' / 'Map'
    mod.mkdir(parents=True)
    (mod / 'everest.yaml').write_text(
        '- Name: Map\n'
        '  Dependencies: [{Name: Everest, Version: 1.8}, {Name: Celeste, Version: 1.4}]\n'
        '  OptionalDependencies: [{Name: Missing}]\n',
        encoding='utf-8',
    )
    assert main(['config', 'set', '-g', '.', '--celeste-version', '1.4']) == 0
    assert main(['config', 'set', '--project', '--everest-version', '1.2']) == 0
    capsys.readouterr()
    assert main(['mods', 'inspect', '-n', 'Map', '--json']) == 0
    assert not json.loads(capsys.readouterr().out)[0]['loaded']
    args = ['mods', 'gaps', '--scope', 'loaded', '--include-optional', '--json']
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main([*args, '--everest-version', '1.8']) == 1
    assert json.loads(capsys.readouterr().out)[0]['name'] == 'Missing'
    assert main([*args, '--everest-version', '1.8', '--celeste-version', '1.3']) == 0
    assert json.loads(capsys.readouterr().out) == []


@pytest.mark.parametrize('output', ['none', 'NULL'])
def test_invalid_output_choice_cannot_partially_update_defaults(
    output: str, isolated_cli: Path
) -> None:
    assert main(['config', 'set', '--lang', 'en', '--output', 'json']) == 0
    path = isolated_cli / 'berries-cli.json'
    before = path.read_bytes()
    with pytest.raises(SystemExit) as error:
        main(['config', 'set', '--lang', 'zh-cn', '--output', output])
    assert error.value.code == 2
    assert path.read_bytes() == before


def test_project_overrides_are_per_key_and_can_be_cleared_from_a_subdirectory(
    tmp_path: Path,
    isolated_cli: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    game = tmp_path / 'game'
    (game / 'Mods' / 'Map').mkdir(parents=True)
    assert main(['config', 'set', '-g', '.', '--output', 'json', '--lang', 'en']) == 0
    user = isolated_cli / 'berries-cli.json'
    original = user.read_bytes()
    project = tmp_path / '.berries-cli.json'
    monkeypatch.chdir(game)
    assert main(['config', 'unset', '--project', 'lang']) == 0
    assert not project.exists()
    assert main(['config', 'set', '--project', '-g', '.', '--output', 'text']) == 0
    assert json.loads(project.read_bytes()) == {'game_dir': str(game), 'output': 'text'}
    capsys.readouterr()
    assert main(['config', 'show']) == 0
    shown = capsys.readouterr().out
    assert str(project) in shown and str(user) in shown
    assert 'lang = en' in shown and 'output = text' in shown and 'output = json' not in shown
    assert main(['mods', 'list']) == 0
    assert '启用 Map' in capsys.readouterr().out
    assert main(['info', '--json', '-g', '..']) == 0
    assert Path(json.loads(capsys.readouterr().out)['game_dir']).resolve() == tmp_path
    assert main(['config', 'unset', '--project', 'output']) == 0
    capsys.readouterr()
    assert main(['info']) == 0
    assert json.loads(capsys.readouterr().out)['game_dir'] == str(game)
    assert main(['config', 'unset', '--project', 'game-dir']) == 0
    capsys.readouterr()
    assert main(['info']) == 0
    assert json.loads(capsys.readouterr().out)['game_dir'] == str(tmp_path)
    assert user.read_bytes() == original


def test_project_discovery_stops_at_nearest_config_or_git_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(['config', 'set', '--project', '--lang', 'zh-cn']) == 0
    nested = tmp_path / 'nested'
    child = nested / 'scripts'
    child.mkdir(parents=True)
    (nested / '.git').touch()
    monkeypatch.chdir(child)
    capsys.readouterr()
    assert main(['config', 'show']) == 0
    assert 'lang = ' not in capsys.readouterr().out
    assert main(['config', 'set', '--project', '--lang', 'en']) == 0
    assert json.loads((nested / '.berries-cli.json').read_bytes()) == {'lang': 'en'}
    (child / '.berries-cli.json').write_text('{"output":"json"}', encoding='utf-8')
    assert main(['config', 'show']) == 0
    shown = capsys.readouterr().out
    assert 'output = json' in shown and 'lang = ' not in shown
    monkeypatch.chdir(tmp_path)
    assert main(['config', 'show']) == 0
    assert 'lang = zh-cn' in capsys.readouterr().out


def test_invalid_project_defaults_do_not_fall_back_or_authorize_writes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / 'Mods' / 'Map').mkdir(parents=True)
    project = tmp_path / '.berries-cli.json'
    project.write_text('{"apply":true}', encoding='utf-8')
    assert main(['config', 'set', '-g', '.']) == 0
    assert main(['mods', 'disable', 'Map']) == 2
    assert str(project) in capsys.readouterr().err
    assert not (tmp_path / 'Mods/blacklist.txt').exists()
    assert main(['config', 'set', '--project', '--lang', 'en']) == 2
    assert project.read_text(encoding='utf-8') == '{"apply":true}'
    assert main(['mods', 'disable', '--help']) == 0


def test_cli_defaults_are_optional_and_do_not_leak_into_explicit_arguments(
    tmp_path: Path,
    isolated_cli: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert main(['config', 'show']) == 0
    assert str(isolated_cli) in capsys.readouterr().out and not isolated_cli.exists()
    with pytest.raises(SystemExit) as missing:
        main(['mods', 'list'])
    assert missing.value.code == 2
    first, second = tmp_path / 'first', tmp_path / 'second'
    (first / 'Mods' / 'One').mkdir(parents=True)
    (second / 'Mods' / 'Two').mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    assert main(['config', 'set', '-g', 'first', '--lang', 'zh-cn']) == 0
    monkeypatch.chdir(second)
    assert main(['config', 'set', '--max-cycle-rounds', '8']) == 0
    assert main(['config', 'show']) == 0
    output = capsys.readouterr().out
    assert 'game-dir = ' + str(first) in output and 'lang = zh-cn' in output
    assert 'max-cycle-rounds = 8' in output
    assert main(['mods', 'list', '--game-dir', str(second)]) == 0
    assert 'Two' in capsys.readouterr().out
    assert main(['mods', 'list']) == 0
    assert 'One' in capsys.readouterr().out
    assert main(['mods', 'disable', 'One']) == 0
    assert not (first / 'Mods/blacklist.txt').exists()
    assert main(['mods', 'disable', 'One', '--apply']) == 0
    assert (first / 'Mods/blacklist.txt').read_text(encoding='utf-8') == 'One\n'
    assert main(['mods', 'enable', 'One', '--apply']) == 0
    assert (first / 'Mods/blacklist.txt').read_bytes() == b''
    assert main(['config', 'unset', 'game-dir', 'lang']) == 0
    with pytest.raises(SystemExit):
        main(['mods', 'list'])
    assert main(['config', 'show']) == 0
    assert 'max-cycle-rounds = 8' in capsys.readouterr().out


def test_saved_versions_and_solver_budget_have_explicit_overrides(tmp_path: Path) -> None:
    mod = tmp_path / 'Mods' / 'Map'
    mod.mkdir(parents=True)
    (mod / 'everest.yaml').write_text(
        '- Name: Map\n  Dependencies: [{Name: Everest, Version: 1.5}]\n', encoding='utf-8'
    )
    assert (
        main(
            [
                'config',
                'set',
                '--game-dir',
                str(tmp_path),
                '--everest-version',
                '1.4',
                '--celeste-version',
                '1.4',
                '--max-cycle-rounds',
                '5',
            ]
        )
        == 0
    )
    assert main(['mods', 'check']) == 1
    assert main(['mods', 'check', '--everest-version', '1.6']) == 0
    assert main(['config', 'set', '--project', '--everest-version', '1.6']) == 0
    assert main(['mods', 'check']) == 0
    assert main(['mods', 'check', '--everest-version', '1.4']) == 1
    _, bound, _ = app.parse_args(['mods', 'enable', 'Map', '--recursive=false'])
    assert 'max_cycle_rounds' not in bound.arguments
    assert main(['mods', 'enable', 'Map', '--max-cycle-rounds', '2']) == 2
    _, bound, _ = app.parse_args(['mods', 'enable', 'Map', '-r'])
    assert bound.arguments['max_cycle_rounds'] == 5
    assert bound.arguments['options'].celeste_version == Version('1.4')
    assert bound.arguments['options'].everest_version == Version('1.6')
    _, bound, _ = app.parse_args(['mods', 'resolve', '-n', 'Map', '--max-cycle-rounds', '3'])
    assert bound.arguments['max_cycle_rounds'] == 3
    assert main(['config', 'unset', '--project', 'everest-version']) == 0
    assert main(['mods', 'check']) == 1
    assert main(['config', 'unset', 'everest-version']) == 0
    assert main(['mods', 'check']) == 0


def test_invalid_config_cannot_authorize_writes_or_break_help(
    isolated_cli: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / 'Mods' / 'Map').mkdir(parents=True)
    assert main(['config', 'set', '-g', str(tmp_path)]) == 0
    path = isolated_cli / 'berries-cli.json'
    original = path.read_bytes()
    for args in (['--max-cycle-rounds', '0'], ['--everest-version', 'bogus'], ['-g', 'absent']):
        assert main(['config', 'set', *args]) == 2
        assert path.read_bytes() == original
    for bad in ('{', '{"game_dir":"relative"}', '{"apply":true}', '{"allow_issues":true}'):
        path.write_text(bad, encoding='utf-8')
        assert main(['mods', 'disable', '-g', str(tmp_path), 'Map']) == 2
        assert str(path) in capsys.readouterr().err
        assert not (tmp_path / 'Mods/blacklist.txt').exists()
        assert main(['mods', 'disable', '--help']) == 0
        assert main(['config', 'set', '--lang', 'en']) == 2
        assert path.read_text(encoding='utf-8') == bad


def test_info_keeps_detection_separate_from_configured_overrides(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(['config', 'set', '-g', str(tmp_path), '--everest-version', '1.6']) == 0
    capsys.readouterr()
    assert main(['info', '--json']) == 0
    record = json.loads(capsys.readouterr().out)
    assert not record['has_assembly'] and not record['has_mod_loader']
    assert record['everest_version'] is None and record['celeste_version'] is None
    assert record['mods_dir'] == str(tmp_path / 'Mods')


def test_json_default_can_be_overridden_for_one_query(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / 'Mods' / 'Map').mkdir(parents=True)
    assert main(['config', 'set', '-g', str(tmp_path), '--output', 'json']) == 0
    capsys.readouterr()
    assert main(['mods', 'list']) == 0
    assert json.loads(capsys.readouterr().out)[0]['file'] == 'Map'
    assert main(['mods', 'list', '--no-json']) == 0
    assert '启用 Map' in capsys.readouterr().out
    assert main(['info']) == 0
    assert json.loads(capsys.readouterr().out)['game_dir'] == str(tmp_path)
