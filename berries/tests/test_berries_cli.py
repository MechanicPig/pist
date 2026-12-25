"""End-to-end Mod CLI checks against isolated installations."""

import json
from codecs import BOM_UTF8
from os.path import samestat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from berries.cli import main
from berries.cli.app import app
from berries.cli.mods import output as cli_output
from berries.file_io import BOM_CHAR
from berries.game import map_data
from berries.game.content import BadZipContentEntry, ContentPath
from berries.game.maps import ModMap
from berries.game.mods import LocalMod, ModManager, ModScanner
from berries.game.mods.dependencies import ModConflictRule
from berries.game.mods.lists import render_list
from berries.game.mods.management import ModAddition, ModEnablePlan
from berries.game.mods.manifest import ModuleSpec
from berries.game.mods.scanner import ModScanError, ModScanStage
from berries.game.version import Version

pytestmark = pytest.mark.usefixtures('isolated_cli')


def _zip(path: Path, manifest: str) -> None:
    with ZipFile(path, 'w') as archive:
        archive.writestr('everest.yaml', manifest)


@pytest.fixture
def game(tmp_path: Path) -> Path:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    _zip(mods / 'Pack.zip', '- Name: Root\n  Dependencies: [{Name: Helper}]\n')
    _zip(mods / 'Other.zip', '- Name: Other\n')
    directory = mods / 'Support'
    directory.mkdir()
    (directory / 'everest.yml').write_text('- Name: Helper\n', encoding='utf-8')
    (directory / 'CollabUtils2CollabID.txt').write_bytes(b'\xff')
    (mods / 'blacklist.txt').write_bytes(
        BOM_UTF8 + b'# Keep\r\nPack.zip\r\n Support \r\nPack.zip\r\nstale.zip'
    )
    return tmp_path


def test_manifest_queries_do_not_require_a_readable_assembly(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (game / 'Celeste.dll').write_bytes(b'broken')
    args = ['-g', str(game), '--json']
    assert main(['mods', 'list', *args]) == 0
    assert [(r['file'], r['enabled']) for r in json.loads(capsys.readouterr().out)] == [
        ('Other.zip', True),
        ('Pack.zip', False),
        ('Support', False),
    ]
    for command, name in [('dependencies', 'Root'), ('dependents', 'Helper')]:
        assert main(['mods', command, '-n', name, *args]) == 0
        (record,) = json.loads(capsys.readouterr().out)
        assert record['source']['file'] == 'Pack.zip'
        assert record['spec']['name'] == 'Helper'

    assert main(['mods', 'orphans', 'Pack.zip', *args]) == 0
    assert json.loads(capsys.readouterr().out) == [{'file': 'Support', 'consumers': ['Pack.zip']}]
    assert main(['mods', 'check', '-g', str(game)]) == 2
    assert 'Celeste.dll' in capsys.readouterr().err


def test_inspect_reports_all_sources_and_root_causes(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'More.zip', '- Name: Extra\n- Name: Helper\n  Version: 2.0\n')
    (mods / 'Support/everest.yml').write_text(
        '- Name: Helper\n  Dependencies: [{Name: Missing}]\n', encoding='utf-8'
    )
    blacklist = mods / 'blacklist.txt'
    before = b'More.zip\n'
    blacklist.write_bytes(before)
    assert main(['mods', 'inspect', '-g', str(game), '-n', 'Root', '-f', 'Support', '--json']) == 0
    root, helper = json.loads(capsys.readouterr().out)
    assert root['enabled'] and not root['loaded']
    assert root['dependencies'][0]['state'] == 'blocked'
    assert root['dependencies'][0]['candidates'] == ['More.zip', 'Support']
    assert (
        root['causes']
        == helper['causes']
        == [{'file': 'Support', 'name': 'Helper', 'requires': 'Missing', 'kind': 'missing'}]
    )
    assert main(['mods', 'inspect', '-g', str(game), '-f', 'More.zip', '--json']) == 0
    results = json.loads(capsys.readouterr().out)
    assert [r['name'] for r in results] == ['Extra', 'Helper']
    assert main(['mods', 'duplicates', '-g', str(game), '--json']) == 0
    results = json.loads(capsys.readouterr().out)
    assert [(r['file'], r['enabled']) for r in results] == [('More.zip', False), ('Support', True)]
    assert blacklist.read_bytes() == before


def test_roots_orphans_and_missing_only_gaps(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flags = ['-g', str(game), '--json']
    assert main(['mods', 'roots', *flags, '--scope', 'loaded']) == 0
    assert [r['name'] for r in json.loads(capsys.readouterr().out)] == ['Other']
    assert main(['mods', 'orphans', 'Pack.zip', *flags]) == 0
    assert json.loads(capsys.readouterr().out) == [{'file': 'Support', 'consumers': ['Pack.zip']}]
    assert main(['mods', 'orphans', 'Pack.zip', *flags, '--enable-only']) == 0
    assert json.loads(capsys.readouterr().out) == []
    _zip(game / 'Mods/New.zip', '- Name: New\n  Dependencies: [{Name: Other, Version: 2.0}]\n')
    assert main(['mods', 'gaps', '-g', str(game)]) == 1
    assert '[version]' in capsys.readouterr().out
    assert main(['mods', 'gaps', *flags]) == 1
    (gap,) = json.loads(capsys.readouterr().out)
    assert gap['source']['file'] == 'New.zip' and gap['required'] == '2.0'
    assert gap['name'] == 'Other' and not gap['compatible']
    assert main(['mods', 'gaps', '-g', str(game), '--missing-only']) == 0
    assert '[version]' not in capsys.readouterr().out


@pytest.mark.parametrize(
    'args',
    [
        ['--apply'],
        ['-f', 'Pack.zip', '--apply'],
        ['-n', 'Root', '--apply'],
        ['Pack.zip', '--apply=yes'],
        ['Pack.zip', '--apply=1', '--', '--apply'],
        ['Pack.zip', '--apply', '--allow-issues=true'],
        ['Pack.zip', '--apply', '--everest-version', 'none'],
        ['Pack.zip', '--apply', '--celeste-version', 'null'],
        ['Pack.zip', '--apply', '-r', '--max-cycle-rounds', '3.5'],
    ],
)
def test_invalid_switch_arguments_never_write(game: Path, args: list[str]) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    with pytest.raises(SystemExit) as error:
        main(['mods', 'enable', '-g', str(game), *args])
    assert error.value.code == 2
    assert path.read_bytes() == before


def test_literal_mod_names_are_not_options_or_json(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'Literal.zip', '- Name: "--apply"\n- Name: "[1,2]"\n')
    for filename in ('--apply', '[1,2]'):
        (mods / filename).mkdir()
    path = mods / 'blacklist.txt'
    before = path.read_bytes()
    assert main(['mods', 'disable', '-g', str(game), '--', '--apply', '[1,2]']) == 0
    out = capsys.readouterr().out
    assert '禁用 --apply' in out and '禁用 [1,2]' in out and 'Literal.zip' not in out
    assert main(['mods', 'resolve', '-g', str(game), '--name=--apply', '--name', '[1,2]']) == 0
    assert 'Literal.zip' in capsys.readouterr().out
    assert path.read_bytes() == before


def test_cli_disambiguates_names_files_and_literal_prefixes(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _zip(
        game / 'Mods' / 'Literal.zip',
        '- Name: Other.zip\n- Name: "file:Other.zip"\n- Name: "name:Other"\n',
    )
    assert main(['mods', 'disable', '-g', str(game), 'Other.zip']) == 0
    assert '禁用 Other.zip' in capsys.readouterr().out
    args = ['mods', 'resolve', '-g', str(game)]
    for name in ('Other.zip', 'file:Other.zip', 'name:Other'):
        assert main([*args, '--name', name]) == 0
        assert '禁用 Other.zip' in capsys.readouterr().out
    assert main([*args, '--file', 'Other.zip']) == 0
    assert '禁用 Literal.zip' in capsys.readouterr().out
    conflict = ['--conflict', 'file:Other.zip', 'Other']
    assert main(['mods', 'check', '-g', str(game), *conflict]) == 0
    assert 'Other 与 file:Other.zip 同时启用' in capsys.readouterr().err
    assert main([*args, '--name', 'file:Other.zip', '--file', 'Other.zip', *conflict]) == 1
    error = capsys.readouterr().err
    assert '请求启用 file:Other.zip' in error and '请求启用文件 Other.zip' in error


def test_resolve_preserves_order_and_literal_values_within_each_option() -> None:
    args = [
        'mods',
        'resolve',
        '-g',
        'GAME',
        '--file',
        'A.zip',
        '--name',
        'file:A.zip',
        '--file=B.zip',
        '--name',
        'null',
        '--exclude',
        'none',
        '-x',
        'D',
        '--exclude',
        'E.zip',
        '-x',
        '[1,2]',
        '-n',
        'Last',
        '--conflict',
        'file:A.zip',
        'B.zip',
        '--conflict',
        'A',
        'B',
        '--conflict',
        'A',
        'B.zip',
    ]
    _, bound, _ = app.parse_args(args)
    assert bound.arguments['name'] == ['file:A.zip', 'null', 'Last']
    assert bound.arguments['file'] == ['A.zip', 'B.zip']
    assert bound.arguments['exclude'] == ['none', 'D', 'E.zip', '[1,2]']
    assert bound.arguments['conflicts'] == [
        ModConflictRule('file:A.zip', 'B.zip'),
        ModConflictRule('A', 'B'),
        ModConflictRule('A', 'B.zip'),
    ]


def test_queries_distinguish_mods_from_module_names_and_preserve_mixed_order(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(
        mods / 'Bundle.zip',
        '- Name: Shared\n  Dependencies: [{Name: X}]\n'
        '- Name: Sibling\n  Dependencies: [{Name: Y}]\n',
    )
    _zip(mods / 'Alt.zip', '- Name: Shared\n  Dependencies: [{Name: Z}]\n')
    _zip(mods / 'Ref.zip', '- Name: Ref\n  Dependencies: [{Name: Sibling}]\n')
    query = ['mods', 'dependencies', '-g', str(game)]
    assert main([*query, '-f', 'Bundle.zip', '--name', 'Shared']) == 0
    assert capsys.readouterr().out.splitlines() == [
        'Bundle.zip Shared → X（必需）',
        'Bundle.zip Sibling → Y（必需）',
        'Alt.zip Shared → Z（必需）',
    ]
    assert main([*query, '-n', 'Shared', '--file', 'Bundle.zip']) == 0
    assert capsys.readouterr().out.splitlines() == [
        'Alt.zip Shared → Z（必需）',
        'Bundle.zip Shared → X（必需）',
        'Bundle.zip Sibling → Y（必需）',
    ]
    assert main(['mods', 'dependents', '-g', str(game), '-f', 'Bundle.zip', '-n', 'Z']) == 0
    assert capsys.readouterr().out.splitlines() == [
        'Ref.zip Ref → Sibling（必需）',
        'Alt.zip Shared → Z（必需）',
    ]


@pytest.mark.parametrize('targets', [['-n', 'B', '-f', 'A.zip'], ['-f', 'A.zip', '-n', 'B']])
def test_resolve_expands_modules_before_pinned_files(game: Path, targets: list[str]) -> None:
    mods = game / 'Mods'
    for root, dep in [('A', 'X'), ('B', 'Y')]:
        _zip(mods / f'{root}.zip', f'- Name: {root}\n  Dependencies: [{{Name: {dep}}}]\n')
        _zip(mods / f'{dep}-old.zip', f'- Name: {dep}\n')
        _zip(mods / f'{dep}-new.zip', f'- Name: {dep}\n  Version: 1.1\n- Name: Shared\n')
    white = game / 'selected.txt'
    assert main(['mods', 'resolve', '-g', str(game), *targets, '--whitelist', str(white)]) == 0
    assert white.read_text(encoding='utf-8').splitlines() == [
        'A.zip',
        'B.zip',
        'X-old.zip',
        'Y-new.zip',
    ]


@pytest.mark.parametrize('option', ['--conflict-files', '--conflict-with-file'])
@pytest.mark.parametrize('action', ['check', 'resolve'])
def test_removed_conflict_options_are_rejected(game: Path, action: str, option: str) -> None:
    args = ['mods', action, '-g', str(game)]
    if action == 'resolve':
        args.extend(['-n', 'Root'])
    with pytest.raises(SystemExit) as error:
        main([*args, option, 'Other.zip', 'Pack.zip'])
    assert error.value.code == 2


@pytest.mark.parametrize(
    'args',
    [
        [],
        ['-x', 'Other.zip'],
        ['Root'],
        ['file:Pack.zip'],
        ['--file', './Pack.zip'],
        ['--file', 'dir/Pack.zip'],
        ['-f', './Pack.zip'],
        ['-n', '--file', 'Pack.zip'],
        ['-n', 'Root', '-x', '-n', 'Helper'],
        ['-n', 'Root', '-xn', 'Other'],
        ['-n', 'Root', '--exclude-name', 'Other'],
        ['--name', 'Root', '--conflict', 'Other', '--conflict', 'A', 'B'],
    ],
)
def test_invalid_resolve_options_never_export(game: Path, args: list[str]) -> None:
    out = game / 'chosen.txt'
    with pytest.raises(SystemExit) as error:
        main(['mods', 'resolve', '-g', str(game), *args, '--whitelist', str(out)])
    assert error.value.code == 2 and not out.exists()


def test_mod_filename_targets_match_the_exact_spelling_used_by_everest(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (game / 'Mods' / 'blacklist.txt').write_text('other.zip\n', encoding='utf-8')
    manager = ModManager.from_game_dir(game)
    assert 'Other.zip' in manager.selection.enabled
    assert manager.disable('Other.zip').changes.to_disable == ('Other.zip',)
    with pytest.raises(ValueError, match='Unknown'):
        manager.disable('other.zip')
    assert main(['mods', 'disable', '-g', str(game), 'other.zip']) == 2
    assert 'other.zip' in capsys.readouterr().err


def test_switch_rejects_module_names_and_never_interprets_prefixes(game: Path) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    for args in (['Root'], ['Root', '-r'], ['file:Pack.zip'], ['Pack.zip', 'Root', '-r']):
        assert main(['mods', 'enable', '-g', str(game), *args, '--apply']) == 2
        assert path.read_bytes() == before
    assert main(['mods', 'disable', '-g', str(game), 'Other', '--apply']) == 2
    assert path.read_bytes() == before
    assert main(['mods', 'remove', '-g', str(game), 'Other']) == 2


def test_incremental_resolve_preserves_installed_files_and_enforces_conflicts(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ['mods', 'resolve', '-g', str(game), '-n', 'Root', '--incremental']
    whitelist = game / 'selected.txt'
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    assert main([*args, '-x', 'Other.zip']) == 1
    assert '已固定启用 Other.zip' in capsys.readouterr().err
    assert main([*args, '--conflict', 'Other', 'Root', '--whitelist', str(whitelist)]) == 1
    assert 'Other 与 Root 同时启用' in capsys.readouterr().err
    assert not whitelist.exists()
    assert main([*args, '--whitelist', str(whitelist)]) == 0
    assert whitelist.read_text(encoding='utf-8').splitlines() == [
        'Other.zip',
        'Pack.zip',
        'Support',
    ]
    assert path.read_bytes() == before


def test_enable_and_disable_round_trip_preserves_comments_and_unrelated_entries(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    orig = path.read_bytes()
    assert main(['mods', 'list', '-g', str(game)]) == 0
    out = capsys.readouterr()
    assert 'Pack.zip' in out.out and 'Helper 1.0' in out.out and not out.err
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '--apply']) == 1
    assert '[disabled]' in capsys.readouterr().err
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '-r']) == 0
    assert path.read_bytes() == orig
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '-r', '--apply']) == 0
    assert path.read_bytes() == BOM_UTF8 + b'# Keep\r\nstale.zip'
    assert main(['mods', 'check', '-g', str(game)]) == 0
    assert main(['mods', 'disable', '-g', str(game), 'Support', '--apply']) == 1
    assert path.read_bytes() == BOM_UTF8 + b'# Keep\r\nstale.zip'
    assert main(['mods', 'disable', '-g', str(game), 'Pack.zip', '-r', '--apply']) == 0
    assert path.read_bytes() == BOM_UTF8 + b'# Keep\r\nstale.zip\r\nPack.zip\r\nSupport\r\n'
    assert ModManager.from_game_dir(game).check().selection.enabled == ('Other.zip',)


def test_leading_feff_survives_apply_first_line_removal_and_export(tmp_path: Path) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    _zip(mods / 'Foo.zip', '- Name: Plain\n')
    special = BOM_CHAR + 'Foo.zip'
    _zip(mods / special, '- Name: Special\n')
    assert main(['mods', 'disable', '-g', str(tmp_path), special, '--apply']) == 0
    assert ModManager.from_game_dir(tmp_path).selection.disabled == (special,)

    (mods / 'blacklist.txt').write_bytes(f'Foo.zip\n{special}\n'.encode())
    assert main(['mods', 'enable', '-g', str(tmp_path), 'Foo.zip', '--apply']) == 0
    assert ModManager.from_game_dir(tmp_path).selection.disabled == (special,)

    white = tmp_path / 'white.txt'
    assert (
        main(
            ['mods', 'resolve', '-g', str(tmp_path), '--name', 'Special', '--whitelist', str(white)]
        )
        == 0
    )
    manager = ModManager.from_game_dir(tmp_path, whitelist_path=white, whitelist_full_override=True)
    assert manager.selection.enabled == (special,)


def test_add_current_directory_uses_its_mod_filename(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = game / 'NewMod'
    source.mkdir()
    monkeypatch.chdir(source)
    assert ModManager.from_game_dir(game).add([Path('.')]).added == ('NewMod',)
    (game / 'Mods' / 'NewMod').mkdir()
    assert main(['mods', 'add', '-g', str(game), '.']) == 2


@pytest.mark.parametrize('name', ['Cache', 'blacklist.txt', 'Notes.txt', 'Ignored.ZIP'])
def test_add_respects_all_directory_entries_in_the_snapshot(game: Path, name: str) -> None:
    mods = game / 'Mods'
    (mods / 'Cache').mkdir()
    (mods / 'Notes.txt').touch()
    (mods / 'Ignored.ZIP').touch()
    inventory = ModScanner(game).scan_manifests()
    assert inventory.occupied_filenames == {p.name for p in mods.iterdir()}
    assert not inventory.skipped_filenames
    manager = ModManager.from_inventory(inventory)
    source = game / name
    source.mkdir()
    with pytest.raises(ValueError, match='Unavailable Mod filename'):
        manager.with_selection(manager.selection).add([source])
    if name.lower() != name and Path(name.lower()) == Path(name):
        with pytest.raises(ValueError, match='Unavailable Mod filename'):
            manager.add([game / name.lower()])


def test_add_respects_occupied_names_of_skipped_mods(game: Path) -> None:
    (game / 'Mods' / 'Bad.zip').write_bytes(b'broken')
    source = game / 'Bad.zip'
    _zip(source, '- Name: Good\n')
    assert main(['mods', 'add', '-g', str(game), str(source), '--skip-unreadable']) == 2
    errors: list[ModScanError] = []
    manager = ModManager.from_game_dir(game, on_error=errors.append)
    with pytest.raises(ValueError, match=r'Bad\.zip'):
        manager.with_selection(manager.selection).add([source])


def _original_error(error: BaseException) -> BaseException:
    while error.__cause__ is not None:
        error = error.__cause__
    return error


@pytest.mark.parametrize(
    ('offset', 'value', 'cause'), [(46, 255, UnicodeDecodeError), (6, 99, NotImplementedError)]
)
def test_bad_zip_directory_uses_open_error_policy(
    game: Path, offset: int, value: int, cause: type[Exception], capsys: pytest.CaptureFixture[str]
) -> None:
    path = game / 'Mods' / 'Bad.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('é', '')
    data = bytearray(path.read_bytes())
    # Corrupt the first UTF-8 filename byte or the required extraction version.
    data[data.index(b'PK\x01\x02') + offset] = value
    path.write_bytes(data)
    with pytest.raises(ModScanError) as error:
        ModScanner(game).scan_manifests()
    assert error.value.stage == ModScanStage.OPEN and error.value.mod_path == path
    assert error.value.relpath == ''
    assert isinstance(error.value.cause, BadZipContentEntry)
    assert isinstance(_original_error(error.value), cause)
    map_file = ModMap(ContentPath('Maps/Test.bin'), LocalMod(path))
    for load in (
        lambda: map_data.load_map_data(map_file),
        lambda: map_data.load_map_data_from_path(path, map_file.file_path),
    ):
        with pytest.raises(ValueError) as invalid:
            load()
        assert isinstance(_original_error(invalid.value), cause)
    assert main(['mods', 'list', '-g', str(game), '--skip-unreadable']) == 0
    assert str(path) in capsys.readouterr().err


def test_explicit_nonrecursive_change_diagnoses_broken_state(game: Path) -> None:
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '--allow-issues', '--apply']) == 1
    assert ModManager.from_game_dir(game).check().selection.enabled == ('Other.zip', 'Pack.zip')
    assert main(['mods', 'check', '-g', str(game)]) == 1
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '-r', '--apply']) == 0
    assert main(['mods', 'disable', '-g', str(game), 'Support', '--dependents', '--apply']) == 0
    assert main(['mods', 'check', '-g', str(game)]) == 0


def test_resolve_exports_complementary_files_for_actual_everest_list_modes(game: Path) -> None:
    mods = game / 'Mods'
    (mods / 'NoManifest').mkdir()
    (mods / 'Cache').mkdir()
    (mods / 'ignored.ZIP').touch()
    orig = (mods / 'blacklist.txt').read_bytes()
    white, black = game / 'yes.txt', game / 'no.txt'
    args = [
        'mods',
        'resolve',
        '-g',
        str(game),
        '--name',
        'Root',
        '--whitelist',
        str(white),
        '--blacklist',
        str(black),
    ]
    assert main(args) == 0
    assert white.read_text(encoding='utf-8') == 'Pack.zip\nSupport\n'
    assert black.read_text(encoding='utf-8') == 'Other.zip\nNoManifest\n'
    assert (mods / 'blacklist.txt').read_bytes() == orig
    for full in (False, True):
        scanner = ModScanner(
            game,
            whitelist_path=white,
            temp_blacklist_path=None if full else black,
            whitelist_full_override=full,
        )
        report = scanner.scan_manifests()
        assert [m.filename for m in report.enabled_mods] == ['Pack.zip', 'Support']
    assert (
        main(
            [
                'mods',
                'check',
                '-g',
                str(game),
                '--whitelist',
                str(white),
                '--whitelist-full-override',
            ]
        )
        == 0
    )
    assert main(args) == 2
    assert (
        main(
            [
                'mods',
                'resolve',
                '-g',
                str(game),
                '--name',
                'ROOT',
                '--blacklist',
                str(game / 'unknown'),
            ]
        )
        == 2
    )
    assert not (game / 'unknown').exists()


def test_add_remove_analyze_external_and_disabled_mods_without_changes(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    candidate = game / 'New.zip'
    _zip(candidate, '- Name: New\n  Dependencies: [{Name: Root}, {Name: Missing, Version: 2.1}]\n')
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    assert main(['mods', 'add', '-g', str(game), str(candidate)]) == 1
    output = capsys.readouterr()
    assert '[missing]' in output.err and 'Missing 2.1' in output.err
    assert '拟添加 New.zip' in output.out
    assert '启用 New.zip' not in output.out
    assert '启用 Pack.zip' in output.out and '启用 Support' in output.out
    assert main(['mods', 'remove', '-g', str(game), 'Pack.zip']) == 0
    output = capsys.readouterr()
    assert '拟移除 Pack.zip' in output.out
    assert '可移除依赖 Support' in output.out
    assert '可禁用依赖' not in output.out and '禁用 Pack.zip' not in output.out
    assert not (game / 'Mods' / 'New.zip').exists()
    assert path.read_bytes() == before
    assert (game / 'Mods' / 'Pack.zip').is_file()
    assert candidate.is_file()


def test_unsatisfied_resolve_and_unreadable_mod_are_visible(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'A.zip', '- Name: A\n  Dependencies: [{Name: B}]\n')
    _zip(mods / 'B.zip', '- Name: B\n  Dependencies: [{Name: A}]\n')
    (mods / 'Bad.zip').write_bytes(b'bad')
    assert main(['mods', 'check', '-g', str(game)]) == 2
    err = capsys.readouterr().err
    assert 'Bad.zip' in err and '--skip-unreadable' in err and '[cycle]' not in err
    assert main(['mods', 'check', '-g', str(game), '--skip-unreadable']) == 1
    err = capsys.readouterr().err
    assert err.count('警告 已跳过') == 1 and 'Bad.zip' in err and '[cycle]' in err
    output = game / 'session.txt'
    assert (
        main(['mods', 'resolve', '-g', str(game), '--name', 'Root', '--whitelist', str(output)])
        == 2
    )
    assert not output.exists()
    resolve = ['mods', 'resolve', '-g', str(game), '--skip-unreadable']
    assert main([*resolve, '--name', 'A', '--whitelist', str(output)]) == 1
    assert not output.exists()
    assert main([*resolve, '--name', 'Root', '--blacklist', str(output)]) == 0
    assert 'Bad.zip' in output.read_text(encoding='utf-8').splitlines()


def test_zip_prefers_first_manifest_and_directory_prefers_yaml(tmp_path: Path) -> None:
    path = tmp_path / 'Both.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('everest.yml', '- Name: First\n')
        archive.writestr('everest.yaml', '- Name: Second\n')
    (tmp_path / 'everest.yml').write_text('- Name: First\n', encoding='utf-8')
    (tmp_path / 'everest.yaml').write_text('- Name: Second\n', encoding='utf-8')
    with LocalMod(path).open() as archive, LocalMod(tmp_path).open() as directory:
        first = archive.read_manifest()
        second = directory.read_manifest()
    assert first and first[0].name == 'First'
    assert second and second[0].name == 'Second'


@pytest.mark.parametrize('name', ['#Comment', ' padded ', 'a\nb', 'a\rb'])
def test_reject_unrepresentable_list_names(name: str) -> None:
    with pytest.raises(ValueError, match='Cannot represent'):
        render_list([name])


def test_mod_cli_preserves_version_text(game: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _zip(
        game / 'Mods' / 'Preview.zip',
        '- Name: Preview\n  Version: 01.02-beta\n'
        '  Dependencies: [{Name: EverestCore, Version: 01.05-preview}]\n',
    )
    assert main(['mods', 'list', '-g', str(game)]) == 0
    assert 'Preview 01.02-beta' in capsys.readouterr().out
    assert main(['mods', 'check', '-g', str(game), '--everest-version', '01.04-dev']) == 1
    err = capsys.readouterr().err
    assert 'EverestCore 01.05-preview' in err and '引擎版本 01.04-dev' in err


def test_check_explicit_everest_version(game: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _zip(
        game / 'Mods' / 'Core.zip',
        '- Name: New\n  Dependencies: [{Name: EverestCore, Version: 1.5}]\n',
    )
    assert main(['mods', 'check', '-g', str(game), '--everest-version', '1.4']) == 1
    err = capsys.readouterr().err
    assert '[version]' in err and 'EverestCore 1.5' in err and '引擎版本 1.4' in err
    assert main(['mods', 'check', '-g', str(game), '--everest-version', '1.5']) == 0


def test_skip_is_explicit_and_impact_uses_only_successful_reads(game: Path) -> None:
    mods = game / 'Mods'
    (mods / 'Bad.zip').write_bytes(b'not a zip')
    (mods / 'blacklist.txt').write_text('', encoding='utf-8')
    with pytest.raises(ModScanError) as caught:
        ModManager.from_game_dir(game)
    assert caught.value.stage == ModScanStage.OPEN
    assert caught.value.mod_path == mods / 'Bad.zip'
    assert caught.value.__cause__ is caught.value.cause
    errors: list[ModScanError] = []
    manager = ModManager.from_game_dir(game, on_error=errors.append)
    assert [e.mod_path.name for e in errors] == ['Bad.zip']
    assert manager.selection.enabled == ('Other.zip', 'Pack.zip', 'Support')
    impact = manager.remove('Pack.zip').impact
    assert impact.affected == ()
    assert impact.orphan_consumers == {'Support': ('Pack.zip',)}
    plan = manager.disable(['Pack.zip'], recursive=True)
    assert plan.impact == impact
    assert plan.changes.to_disable == ('Pack.zip', 'Support')
    with pytest.raises(ValueError, match='Unknown'):
        manager.remove('Bad.zip')


def test_no_list_is_written_when_second_output_would_overwrite_a_file(game: Path) -> None:
    black, white = game / 'new.txt', game / 'already-exists.txt'
    white.write_text('unchanged', encoding='utf-8')
    assert (
        main(
            [
                'mods',
                'resolve',
                '-g',
                str(game),
                '--name',
                'Root',
                '--blacklist',
                str(black),
                '--whitelist',
                str(white),
            ]
        )
        == 2
    )
    assert not black.exists() and white.read_text(encoding='utf-8') == 'unchanged'


@pytest.mark.parametrize(('command', 'name'), [('dependencies', 'Root'), ('dependents', 'Helper')])
def test_declaration_json_preserves_omitted_versions(
    game: Path, capsys: pytest.CaptureFixture[str], command: str, name: str
) -> None:
    assert main(['mods', command, '-g', str(game), '-n', name, '-r', '--json']) == 0
    (record,) = json.loads(capsys.readouterr().out)
    assert record['source']['file'] == 'Pack.zip'
    assert record['spec'] == {'name': 'Helper', 'version': None}
    assert record['optional'] is False


def test_query_declarations_without_requiring_installation_or_activation(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _zip(
        game / 'Mods' / 'New.zip',
        '- Name: New\n  OptionalDependencies: [{Name: Root, Version: 2.0}, '
        '{Name: Root, Version: 2.0-beta}, {Name: Missing}, {Name: Missing}]\n',
    )
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    assert main(['mods', 'dependencies', '-g', str(game), '--name', 'New', '-r']) == 0
    assert capsys.readouterr().out == ''
    assert (
        main(['mods', 'dependencies', '-g', str(game), '--name', 'New', '-r', '--include-optional'])
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        'New.zip New → Root 2.0（可选）',
        'Pack.zip Root → Helper（必需）',
        'New.zip New → Missing（可选）',
    ]
    assert (
        main(['mods', 'dependents', '-g', str(game), '--name', 'Missing', '--include-optional'])
        == 0
    )
    assert capsys.readouterr().out.strip() == 'New.zip New → Missing（可选）'
    assert (
        main(
            ['mods', 'dependents', '-g', str(game), '--file', 'Support', '-r', '--include-optional']
        )
        == 0
    )
    assert capsys.readouterr().out.splitlines() == [
        'Pack.zip Root → Helper（必需）',
        'New.zip New → Root 2.0（可选）',
    ]
    assert path.read_bytes() == before


@pytest.mark.parametrize(('action', 'first'), [('dependencies', 'Root'), ('dependents', 'Helper')])
def test_invalid_last_selector_does_not_print_partial_declarations(
    game: Path, capsys: pytest.CaptureFixture[str], action: str, first: str
) -> None:
    assert main(['mods', action, '-g', str(game), '--name', first, '--file', 'Absent.zip']) == 2
    output = capsys.readouterr()
    assert not output.out and "Unknown Mod filename: 'Absent.zip'" in output.err


def test_enable_and_add_use_solver_options_without_writing(game: Path) -> None:
    new = game / 'New.zip'
    _zip(new, '- Name: New\n  Dependencies: [{Name: Root}]\n')
    blacklist = game / 'Mods/blacklist.txt'
    before = blacklist.read_bytes()
    for operation in (['enable', '-r', 'Pack.zip', '--apply'], ['add', str(new)]):
        args = ['mods', *operation, '-g', str(game), '--include-optional']
        assert main([*args, '-x', 'Support']) == 1
        assert main([*args, '--conflict', 'Root', 'Other']) == 1
    assert main(['mods', 'enable', 'Pack.zip', '-x', 'Support', '--apply', '-g', str(game)]) == 2
    assert blacklist.read_bytes() == before


def test_addition_distinguishes_new_files_from_existing_switches(game: Path) -> None:
    new = game / 'New.zip'
    _zip(new, '- Name: New\n  Dependencies: [{Name: Root}]\n')
    manager = ModManager.from_game_dir(game)
    addition = manager.add([new])
    assert addition.added == ('New.zip',)
    assert isinstance(addition, ModAddition) and isinstance(addition, ModEnablePlan)
    assert addition.changes.to_enable == ('Pack.zip', 'Support')
    assert addition.selection.enabled == ('New.zip', 'Other.zip', 'Pack.zip', 'Support')
    assert addition.loading.providers['New'].filename == 'New.zip'
    assert addition.can_apply() and not addition.issues
    assert manager.selection.enabled == ('Other.zip',)
    assert 'New.zip' not in manager.mods


def test_addition_keeps_solver_failures_separate_from_loading_issues(game: Path) -> None:
    candidate = game / 'New.zip'
    _zip(candidate, '- Name: New\n  Dependencies: [{Name: Missing}]\n')
    addition = ModManager.from_game_dir(game).add([candidate])
    assert addition.added == ('New.zip',)
    assert addition.resolution_issues
    assert not addition.can_apply(allow_issues=True)
    assert not addition.changes.to_enable and not addition.changes.to_disable


def test_skip_undecodable_disabled_manifest_without_dummy_provider(game: Path) -> None:
    path = game / 'Mods' / 'Support' / 'everest.yml'
    path.write_bytes(b'\xff')
    with pytest.raises(ModScanError) as failure:
        ModManager.from_game_dir(game)
    assert failure.value.disabled and failure.value.stage == ModScanStage.TEXT
    assert failure.value.relpath == path.name
    errors: list[ModScanError] = []
    manager = ModManager.from_game_dir(game, on_error=errors.append)
    assert [(err.stage, err.disabled) for err in errors] == [(ModScanStage.TEXT, True)]
    assert 'Support' not in manager.mods
    assert manager.selection.disabled == ('Pack.zip',)
    assert manager.graph.providers('_dir_Support') == ()
    (issue,) = manager.enable('Pack.zip', recursive=True).issues
    assert issue.kind == 'missing' and issue.spec and issue.spec.name == 'Helper'

    def abort(error: ModScanError) -> None:
        raise ValueError('Abort scan') from error

    with pytest.raises(ValueError, match='Abort scan') as caught:
        ModManager.from_game_dir(game, on_error=abort)
    assert isinstance(caught.value.__cause__, ModScanError)


def test_invalid_disabled_manifest_warns_and_keeps_only_dummy_identity(
    game: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = game / 'Mods' / 'Support' / 'everest.yml'
    path.write_text(
        '- Name: Helper\n  Version: 1\n  Dependencies: [{Name: Missing}]\n', encoding='utf-8'
    )
    manager = ModManager.from_game_dir(game)
    assert len(caplog.records) == 1
    assert 'dummy' in caplog.text and 'Support' in caplog.text and path.name in caplog.text
    assert manager.selection.disabled == ('Pack.zip', 'Support')
    support = manager.mods['Support']
    assert support.module_names == ['_dir_Support']
    assert support.primary is not None and support.primary.version is not None
    assert support.primary.version.text == '0.0.0-dummy'
    assert manager.graph.providers('Helper') == ()
    assert next(manager.graph.iter_dependencies(manager.mods['Support']), None) is None
    assert not manager.resolve(keep_enabled='Support').issues
    (issue,) = manager.enable('Pack.zip', recursive=True).issues
    assert issue.kind == 'missing' and issue.spec and issue.spec.name == 'Helper'

    caplog.clear()
    errors: list[ModScanError] = []
    reported = ModManager.from_game_dir(game, on_error=errors.append)
    assert not caplog.records
    assert reported.mods['Support'].manifest == manager.mods['Support'].manifest
    assert [(err.stage, err.disabled) for err in errors] == [(ModScanStage.MANIFEST, True)]
    assert errors[0].relpath == path.name

    def abort(error: ModScanError) -> None:
        raise ValueError('Rejected fallback') from error

    with pytest.raises(ValueError, match='Rejected fallback') as caught:
        ModManager.from_game_dir(game, on_error=abort)
    assert isinstance(caught.value.__cause__, ModScanError)


def test_scan_failure_prevents_write_even_when_load_issues_allowed(game: Path) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    (game / 'Mods' / 'Bad.zip').write_bytes(b'bad')
    args = ['mods', 'enable', '-g', str(game), 'Pack.zip', '-r', '--apply', '--allow-issues']
    assert main(args) == 2
    assert path.read_bytes() == before
    assert main([*args, '--skip-unreadable']) == 0
    assert path.read_bytes() == BOM_UTF8 + b'# Keep\r\nstale.zip'


def test_add_handles_scan_errors_at_the_input_boundary(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad, good = game / 'Broken.zip', game / 'Good.zip'
    bad.write_bytes(b'not a ZIP')
    _zip(good, '- Name: Good\n')
    manager = ModManager.from_game_dir(game)
    with pytest.raises(ModScanError) as caught:
        manager.add([bad, good])
    assert caught.value.mod_path == bad
    errors: list[ModScanError] = []
    addition = manager.add([bad, good], on_error=errors.append)
    assert [e.mod_path for e in errors] == [bad]
    assert addition.added == ('Good.zip',)
    assert not addition.issues
    args = ['mods', 'add', '-g', str(game), str(bad), str(good)]
    assert main(args) == 2
    capsys.readouterr()
    assert main([*args, '--skip-unreadable']) == 0
    output = capsys.readouterr()
    assert 'Broken.zip' in output.err and 'Broken.zip' not in output.out
    assert '拟添加 Good.zip' in output.out


def test_manifest_only_keeps_mods_with_no_manifest(game: Path) -> None:
    (game / 'Mods' / 'Loose').mkdir()
    manager = ModManager.from_game_dir(game)
    assert manager.mods['Loose'].module_names == ['_dir_Loose']


@pytest.mark.parametrize('skip', [False, True])
def test_bad_manifest_is_kept_in_add_list_and_exported_selection(
    game: Path, capsys: pytest.CaptureFixture[str], skip: bool
) -> None:
    extra = ['--skip-unreadable'] if skip else []
    path = game / 'v1.1-IllusionBSide.zip'
    _zip(
        path,
        '- Name: IllusionBSide\n  Version: 1\n  Dependencies: [{Name: NotInstalled}]\n',
    )
    errors: list[ModScanError] = []
    addition = ModManager.from_game_dir(game).add([path], on_error=errors.append)
    assert addition.added == (path.name,)
    assert not addition.issues
    assert len(errors) == 1 and errors[0].stage == ModScanStage.MANIFEST
    assert main(['mods', 'add', '-g', str(game), str(path), *extra]) == 0
    output = capsys.readouterr()
    assert f'拟添加 {path.name}' in output.out
    assert output.err.count('警告') == 1 and 'dummy' in output.err and '已跳过' not in output.err

    (game / 'Mods' / path.name).write_bytes(path.read_bytes())
    assert main(['mods', 'list', '-g', str(game), *extra]) == 0
    listing = capsys.readouterr()
    assert f'启用 {path.name} _zip_v1.1-IllusionBSide 0.0.0-dummy' in listing.out
    assert listing.err.count('警告') == 1 and '已跳过' not in listing.err
    white, black = game / 'enabled.txt', game / 'disabled.txt'
    assert (
        main(
            [
                'mods',
                'resolve',
                '-g',
                str(game),
                '--file',
                path.name,
                '--whitelist',
                str(white),
                '--blacklist',
                str(black),
                *extra,
            ]
        )
        == 0
    )
    assert white.read_text(encoding='utf-8').splitlines() == [path.name]
    assert path.name not in black.read_text(encoding='utf-8').splitlines()
    assert main(['mods', 'disable', '-g', str(game), path.name, '--apply', *extra]) == 0
    assert (
        path.name in (game / 'Mods' / 'blacklist.txt').read_text(encoding='utf-8-sig').splitlines()
    )


def test_inventory_is_complete_but_cannot_replace_content_scan(game: Path) -> None:
    from berries import CampaignCatalog
    from berries.game.mods.inventory import ModInfo

    scanner = ModScanner(game)
    inventory = scanner.scan_manifests()
    assert all(type(mod) is ModInfo for mod in inventory.mods)
    assert [mod.is_archive for mod in inventory.mods] == [True, True, False]
    manager = ModManager.from_inventory(inventory)
    assert manager.selection.disabled == ('Pack.zip', 'Support')
    assert manager.mods['Support'] is inventory.mods[-1]
    with pytest.raises(TypeError, match='content scan'):
        CampaignCatalog.from_game_dir(game, scan_report=inventory)  # pyright: ignore[reportArgumentType]
    partial = scanner.scan()
    with pytest.raises(ValueError, match='Incomplete inventory'):
        ModManager(partial.mods, disabled=partial.disabled_filenames)
    with pytest.raises(TypeError, match='ModInventory'):
        ModManager.from_inventory(partial)  # pyright: ignore[reportArgumentType]


def test_add_uses_captured_source_kinds_even_for_zip_named_directory(game: Path) -> None:
    folder = game / 'Mods' / 'A.zip'
    folder.mkdir()
    (folder / 'everest.yaml').write_text('- Name: Other', encoding='utf-8')
    manager = ModManager.from_game_dir(game)
    assert not manager.mods['A.zip'].is_archive
    folder.rename(game / 'Moved')
    addition = manager.add([])
    assert addition.selection == manager.selection
    assert addition.issues == manager.check().issues


def test_solver_conflict_is_not_an_applicable_plan(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'X.zip', '- Name: X\n  Dependencies: [{Name: Helper, Version: 2.0}]\n')
    _zip(mods / 'V2.zip', '- Name: Helper\n  Version: 2.0\n')
    path = mods / 'blacklist.txt'
    path.write_text('X.zip\nV2.zip\nSupport\nPack.zip\n', encoding='utf-8')
    before = path.read_bytes()
    args = [
        'mods',
        'enable',
        '-g',
        str(game),
        'Pack.zip',
        'X.zip',
        '-r',
        '--apply',
        '--allow-issues',
    ]
    assert main(args) == 1
    err = capsys.readouterr().err
    assert '[conflict]' in err and 'Pack.zip Root → Helper 1.0' in err
    assert 'X.zip X → Helper 2.0' in err and 'V2.zip' in err
    assert path.read_bytes() == before


@pytest.mark.parametrize('failure', ['deflate', 'encrypted', 'unsupported'])
def test_unreadable_zip_members_use_scan_error_policy(
    game: Path, capsys: pytest.CaptureFixture[str], failure: str
) -> None:
    path = game / 'Mods' / 'Broken.zip'
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr('everest.yaml', '- Name: Broken\n')
        info = archive.getinfo('everest.yaml')
    data = bytearray(path.read_bytes())
    directory = data.index(b'PK\x01\x02')
    if failure == 'deflate':
        payload = info.header_offset + 30 + len(info.filename) + len(info.extra)
        data[payload] = 0xFF  # Reserved DEFLATE block type.
    elif failure == 'encrypted':
        data[directory + 8] |= 1
    else:
        data[directory + 10] = 99
    path.write_bytes(data)
    with pytest.raises(ModScanError) as caught:
        ModManager.from_game_dir(game)
    assert caught.value.stage == ModScanStage.TEXT
    assert caught.value.mod_path == path and caught.value.relpath == 'everest.yaml'
    args = ['mods', 'list', '-g', str(game)]
    assert main(args) == 2
    assert 'Broken.zip' in capsys.readouterr().err
    assert main([*args, '--skip-unreadable']) == 0
    output = capsys.readouterr()
    assert 'Broken.zip' in output.err and 'Broken.zip' not in output.out
    assert 'Pack.zip' in output.out


@pytest.mark.parametrize('during_apply', [False, True])
def test_bad_blacklist_keeps_its_location_and_prevents_writes(
    game: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    during_apply: bool,
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    if during_apply:
        read = Path.read_bytes

        def read_after_edit(file: Path) -> bytes:
            if file == path:
                file.write_bytes(b'\xff')
            return read(file)

        monkeypatch.setattr(Path, 'read_bytes', read_after_edit)
    else:
        path.write_bytes(b'\xff')
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '-r', '--apply']) == 2
    error = capsys.readouterr().err
    assert error.count(str(path)) == 1 and '0xff' in error
    assert '--skip-unreadable' not in error and 'Traceback' not in error
    with path.open('rb') as file:
        assert file.read() == b'\xff'


def test_switch_applies_only_planned_changes_to_the_latest_blacklist(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    path.write_bytes(b'Pack.zip\n')
    before = path.stat()
    show_plan = cli_output.show_plan

    def edit_after_preview(plan: ModEnablePlan) -> None:
        show_plan(plan)
        path.write_bytes(b'# New comment\r\nPack.zip\r\nOther.zip\r\n')

    monkeypatch.setattr(cli_output, 'show_plan', edit_after_preview)
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '-r', '--apply']) == 0
    assert path.read_bytes() == b'# New comment\r\nOther.zip\r\n'
    assert samestat(before, path.stat())
    assert ModManager.from_game_dir(game).selection.disabled == ('Other.zip',)


def test_disable_creates_missing_blacklist_only_on_apply(tmp_path: Path) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    _zip(mods / 'Map.zip', '- Name: Map\n')
    path = mods / 'blacklist.txt'
    args = ['mods', 'disable', '-g', str(tmp_path), 'Map.zip']
    assert main(args) == 0
    assert not path.exists()
    assert main([*args, '--apply']) == 0
    assert path.read_bytes() == b'Map.zip\n'
    assert ModManager.from_game_dir(tmp_path).selection.disabled == ('Map.zip',)


def test_switch_reports_write_errors(
    game: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def denied(path: Path, data: bytes) -> int:
        raise PermissionError(f'Cannot write {path}')

    monkeypatch.setattr(Path, 'write_bytes', denied)
    assert main(['mods', 'enable', '-g', str(game), 'Pack.zip', '-r', '--apply']) == 2
    output = capsys.readouterr()
    assert 'Cannot write' in output.err and 'blacklist.txt' in output.err
    assert '已更新' not in output.out


def test_gaps_queries_disabled_files_without_installing_or_touching_the_list(
    game: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    _zip(
        game / 'Mods' / 'Pack.zip',
        '- Name: Root\n  Dependencies: [{Name: X}, {Name: Helper, Version: 2.0}, {Name: Everest}]\n  OptionalDependencies: [{Name: Optional}]\n- Name: Second\n  Dependencies: [{Name: X, Version: 1.2}]\n',
    )
    args = ['mods', 'gaps', '-g', str(game)]
    assert main([*args, '--scope', 'enabled']) == 0
    capsys.readouterr()
    assert main(args) == 1
    output = capsys.readouterr().out
    assert output.count('[missing] X') == 1
    assert 'Pack.zip Root → 1.0' in output and 'Pack.zip Second → 1.2' in output
    assert '[version] Helper' in output and 'Support 1.0' in output
    assert 'Optional' not in output and 'Everest' not in output
    assert main([*args, '--include-optional']) == 1
    assert '[missing] Optional' in capsys.readouterr().out
    assert path.read_bytes() == before


def test_gaps_loaded_scope_only_includes_registered_modules(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _zip(
        game / 'Mods' / 'Bundle.zip',
        '- Name: Blocked\n  Dependencies: [{Name: Missing}]\n'
        '- Name: Loaded\n  OptionalDependencies: [{Name: Optional}]\n',
    )
    args = ['mods', 'gaps', '-g', str(game), '--scope']
    assert main([*args, 'enabled']) == 1
    assert '[missing] Missing' in capsys.readouterr().out
    assert main([*args, 'loaded']) == 0
    assert main([*args, 'loaded', '--include-optional']) == 1
    output = capsys.readouterr().out
    assert '[missing] Optional' in output and '[missing] Missing' not in output


def test_conflict_output_preserves_version_text_and_module_names(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manager = ModManager.from_game_dir(game)
    helper = ModuleSpec(name='Helper', version=Version('01.0-beta'))
    rule = ModConflictRule('Root', helper, 'Other')
    plan = manager.resolve(['Root', 'Other'], conflicts=[rule])
    assert not plan.can_apply()
    cli_output.show_plan(plan)
    assert 'Helper 01.0-beta 与 Other 与 Root 同时启用' in capsys.readouterr().err


def test_explicit_conflict_is_advisory_for_checks_and_required_for_export(
    game: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    path.write_bytes(b'')
    conflict = ['--conflict', 'Root', 'Other']
    assert main(['mods', 'check', '-g', str(game), *conflict]) == 0
    assert '警告 Other 与 Root' in capsys.readouterr().err
    args = ['mods', 'resolve', '-g', str(game), '--name', 'Root', *conflict]
    out = game / 'chosen.txt'
    assert main([*args, '--name', 'Other', '--whitelist', str(out)]) == 1
    assert '[conflict]' in capsys.readouterr().err and not out.exists()
    assert main([*args, '--exclude', 'Support', '--whitelist', str(out)]) == 1
    assert '指定禁用 Support' in capsys.readouterr().err and not out.exists()
    assert main([*args, '-x', 'Other', '--whitelist', str(out)]) == 2
    assert 'Unknown Mod filename' in capsys.readouterr().err and not out.exists()
    assert main([*args, '-x', 'Other.zip', '--whitelist', str(out)]) == 0
    assert out.read_text(encoding='utf-8').splitlines() == ['Pack.zip', 'Support']
    assert path.read_bytes() == b''


def test_conflict_with_a_repeated_member_cannot_exclude_a_single_mod(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    conflict = ['--conflict', 'Root', 'Root']
    out = game / 'chosen.txt'
    for args in (
        ['check', '-g', str(game)],
        ['resolve', '-g', str(game), '--name', 'Root', '--whitelist', str(out)],
    ):
        with pytest.raises(SystemExit) as error:
            main(['mods', *args, *conflict])
        assert error.value.code == 2
        assert 'distinct' in capsys.readouterr().err
    assert not out.exists()


def test_repeatable_conflict_pairs_and_targets(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rules = ['--conflict', 'Root', 'Other', '--conflict', 'Helper', 'Other']
    (game / 'Mods' / 'blacklist.txt').write_bytes(b'')
    assert main(['mods', 'check', '-g', str(game), *rules]) == 0
    err = capsys.readouterr().err
    assert '警告 Other 与 Root' in err and '警告 Helper 与 Other' in err
    assert (
        main(['mods', 'resolve', '-g', str(game), '--name', 'Root', '--name', 'Other', *rules]) == 1
    )
    with pytest.raises(SystemExit) as error:
        main(['mods', 'resolve', '-g', str(game), '--name', 'Root', *rules[:-1]])
    assert error.value.code == 2


def test_combined_conflict_names_the_excluded_candidate_and_the_duplicate_pair(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'One.zip', '- Name: A\n')
    _zip(mods / 'Two.zip', '- Name: A\n- Name: Shared\n')
    _zip(mods / 'Other.zip', '- Name: B\n- Name: Shared\n')
    args = [
        'mods',
        'resolve',
        '-g',
        str(game),
        '--name',
        'A',
        '--file',
        'Other.zip',
        '--exclude',
        'One.zip',
    ]
    assert main(args) == 1
    error = capsys.readouterr().err
    assert '[conflict] 以下条件无法同时满足' in error
    lines = error.splitlines()
    assert any(line.startswith('  请求启用 A') for line in lines)
    assert '  指定禁用 One.zip' in lines
    assert '  请求启用文件 Other.zip' in lines
    assert '均提供 Shared' in error and 'Two.zip' in error


def test_custom_conflict_keeps_exclusion_and_both_requested_targets(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'One.zip', '- Name: A\n')
    _zip(mods / 'Two.zip', '- Name: A\n- Name: Shared\n')
    _zip(mods / 'Other.zip', '- Name: B\n')
    args = [
        'mods',
        'resolve',
        '-g',
        str(game),
        '--name',
        'A',
        '--file',
        'Other.zip',
        '--exclude',
        'One.zip',
        '--conflict',
        'Shared',
        'B',
    ]
    assert main(args) == 1
    error = capsys.readouterr().err
    assert error.count('B 与 Shared 同时启用') == 1
    assert '请求启用 A' in error and '请求启用文件 Other.zip' in error
    assert '指定禁用 One.zip' in error and 'Two.zip' in error


def test_explicit_optional_activation_requires_recursive_mode(game: Path) -> None:
    _zip(game / 'Mods' / 'Pack.zip', '- Name: Root\n  OptionalDependencies: [{Name: Helper}]\n')
    args = ['mods', 'enable', '-g', str(game), 'Pack.zip', '--include-optional', '--apply']
    assert main(args) == 2
    assert ModManager.from_game_dir(game).selection.disabled == ('Pack.zip', 'Support')
    assert main([*args, '-r']) == 0
    assert not ModManager.from_game_dir(game).selection.disabled


def test_cycle_summary_follows_real_declarations(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _zip(game / 'Mods' / 'A.zip', '- Name: A\n  Dependencies: [{Name: B}]\n')
    _zip(game / 'Mods' / 'B.zip', '- Name: B\n  Dependencies: [{Name: A}]\n')
    assert main(['mods', 'resolve', '-g', str(game), '--name', 'A']) == 1
    error = capsys.readouterr().err
    assert 'A → B → A' in error or 'B → A → B' in error
    assert 'A → A' not in error and 'B → B' not in error


def test_cycle_limit_blocks_writes_until_an_alternative_is_found(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'New.zip', '- Name: A\n  Version: 1.1\n  Dependencies: [{Name: B}]\n')
    _zip(mods / 'Old.zip', '- Name: A\n')
    _zip(mods / 'B.zip', '- Name: B\n  Dependencies: [{Name: A}]\n')
    _zip(game / 'Map.zip', '- Name: Map\n  Dependencies: [{Name: A}]\n')
    _zip(mods / 'Installed.zip', '- Name: Installed\n  Dependencies: [{Name: A}]\n')
    blacklist = mods / 'blacklist.txt'
    orig = b'New.zip\nOld.zip\nB.zip\nInstalled.zip\n'
    blacklist.write_bytes(orig)
    whitelist = game / 'on.txt'
    resolve = ['mods', 'resolve', '-g', str(game), '--name', 'A', '--whitelist', str(whitelist)]
    enable = ['mods', 'enable', '-g', str(game), 'Installed.zip', '--apply', '--allow-issues']
    add = ['mods', 'add', '-g', str(game), str(game / 'Map.zip')]
    for args in (resolve, [*enable, '-r'], add):
        assert main([*args, '--max-cycle-rounds', '1']) == 1
        error = capsys.readouterr().err
        assert '[limit]' in error and '--max-cycle-rounds' in error and '[conflict]' not in error
    assert main([*resolve, '--max-cycle-rounds', '0']) == 2
    assert main([*enable, '--max-cycle-rounds', '2']) == 2
    assert not whitelist.exists() and blacklist.read_bytes() == orig
    assert main([*resolve, '--max-cycle-rounds', '2']) == 0
    assert whitelist.read_text(encoding='utf-8') == 'Old.zip\n'
    assert main([*add, '--max-cycle-rounds', '2']) == 0
    assert not (mods / 'Map.zip').exists() and blacklist.read_bytes() == orig
    assert main([*enable, '-r', '--max-cycle-rounds', '2']) == 0
    assert blacklist.read_bytes() == b'New.zip\nB.zip\n'
