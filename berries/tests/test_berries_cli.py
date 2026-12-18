"""End-to-end Mod CLI checks against isolated installations."""

from collections.abc import Iterable
from os.path import samestat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from berries.__main__ import main
from berries.game import map_data
from berries.game.content import BadZipContentEntry, ContentPath
from berries.game.maps import ModMap
from berries.game.mod_scan import ModScanError, ModScanner, ModScanStage
from berries.game.mods import (
    DepImpact,
    LocalMod,
    ModEnablePlan,
    ModManager,
)
from berries.game.mods.lists import render_list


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
        b'\xef\xbb\xbf# Keep\r\nPack.zip\r\n Support \r\nPack.zip\r\nstale.zip'
    )
    return tmp_path


def test_enable_and_disable_round_trip_preserves_comments_and_unrelated_entries(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    original = path.read_bytes()
    assert main(['mods', 'list', str(game)]) == 0
    out = capsys.readouterr()
    assert 'Pack.zip' in out.out and 'Helper 1.0' in out.out and not out.err
    assert main(['mods', 'enable', str(game), 'Root', '--apply']) == 1
    assert '[disabled]' in capsys.readouterr().err
    assert main(['mods', 'enable', str(game), 'Root', '-r']) == 0
    assert path.read_bytes() == original
    assert main(['mods', 'enable', str(game), 'Root', '-r', '--apply']) == 0
    assert path.read_bytes() == b'\xef\xbb\xbf# Keep\r\nstale.zip'
    assert main(['mods', 'check', str(game)]) == 0
    assert main(['mods', 'disable', str(game), 'Support', '--apply']) == 1
    assert path.read_bytes() == b'\xef\xbb\xbf# Keep\r\nstale.zip'
    assert main(['mods', 'disable', str(game), 'Root', '-r', '--apply']) == 0
    assert path.read_bytes() == b'\xef\xbb\xbf# Keep\r\nstale.zip\r\nPack.zip\r\nSupport\r\n'
    assert ModManager.from_game_dir(game).check().selection.enabled == ('Other.zip',)


def test_leading_feff_survives_apply_first_line_removal_and_export(tmp_path: Path) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    _zip(mods / 'Foo.zip', '- Name: Plain\n')
    _zip(mods / '\ufeffFoo.zip', '- Name: Special\n')
    assert main(['mods', 'disable', str(tmp_path), 'Special', '--apply']) == 0
    assert ModManager.from_game_dir(tmp_path).selection.disabled == ('\ufeffFoo.zip',)

    (mods / 'blacklist.txt').write_bytes('Foo.zip\n\ufeffFoo.zip\n'.encode())
    assert main(['mods', 'enable', str(tmp_path), 'Plain', '--apply']) == 0
    assert ModManager.from_game_dir(tmp_path).selection.disabled == ('\ufeffFoo.zip',)

    white = tmp_path / 'white.txt'
    assert main(['mods', 'resolve', str(tmp_path), 'Special', '--whitelist', str(white)]) == 0
    manager = ModManager.from_game_dir(tmp_path, whitelist_path=white, whitelist_full_override=True)
    assert manager.selection.enabled == ('\ufeffFoo.zip',)


def test_add_current_directory_uses_its_package_name(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = game / 'NewMod'
    source.mkdir()
    monkeypatch.chdir(source)
    assert ModManager.from_game_dir(game).add([Path('.')]).added == ('NewMod',)
    (game / 'Mods' / 'NewMod').mkdir()
    assert main(['mods', 'add', str(game), '.']) == 2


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


def test_add_respects_occupied_names_of_skipped_packages(game: Path) -> None:
    (game / 'Mods' / 'Bad.zip').write_bytes(b'broken')
    source = game / 'Bad.zip'
    _zip(source, '- Name: Good\n')
    assert main(['mods', 'add', str(game), str(source), '--skip-unreadable']) == 2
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
def test_bad_zip_directory_uses_package_error_policy(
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
    assert error.value.stage == ModScanStage.PACKAGE and error.value.path == path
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
    assert main(['mods', 'list', str(game), '--skip-unreadable']) == 0
    assert str(path) in capsys.readouterr().err


def test_explicit_nonrecursive_change_diagnoses_broken_state(game: Path) -> None:
    assert main(['mods', 'enable', str(game), 'Root', '--allow-issues', '--apply']) == 1
    assert ModManager.from_game_dir(game).check().selection.enabled == ('Other.zip', 'Pack.zip')
    assert main(['mods', 'check', str(game)]) == 1
    assert main(['mods', 'enable', str(game), 'Root', '-r', '--apply']) == 0
    assert main(['mods', 'disable', str(game), 'Helper', '--dependents', '--apply']) == 0
    assert main(['mods', 'check', str(game)]) == 0


def test_resolve_exports_complementary_files_for_actual_everest_list_modes(game: Path) -> None:
    mods = game / 'Mods'
    (mods / 'NoManifest').mkdir()
    (mods / 'Cache').mkdir()
    (mods / 'ignored.ZIP').touch()
    original = (mods / 'blacklist.txt').read_bytes()
    white, black = game / 'yes.txt', game / 'no.txt'
    args = [
        'mods',
        'resolve',
        str(game),
        'Root',
        '--whitelist',
        str(white),
        '--blacklist',
        str(black),
    ]
    assert main(args) == 0
    assert white.read_text(encoding='utf-8') == 'Pack.zip\nSupport\n'
    assert black.read_text(encoding='utf-8') == 'Other.zip\nNoManifest\n'
    assert (mods / 'blacklist.txt').read_bytes() == original
    for full in (False, True):
        scanner = ModScanner(
            game,
            whitelist_path=white,
            temporary_blacklist_path=None if full else black,
            whitelist_full_override=full,
        )
        report = scanner.scan_manifests()
        assert [m.filename for m in report.enabled_mods] == ['Pack.zip', 'Support']
    assert (
        main(['mods', 'check', str(game), '--whitelist', str(white), '--whitelist-full-override'])
        == 0
    )
    assert main(args) == 2
    assert main(['mods', 'resolve', str(game), 'ROOT', '--blacklist', str(game / 'unknown')]) == 2
    assert not (game / 'unknown').exists()


def test_add_remove_analyze_external_and_disabled_packages_without_changes(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    candidate = game / 'New.zip'
    _zip(candidate, '- Name: New\n  Dependencies: [{Name: Root}, {Name: Missing, Version: 2.1}]\n')
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    assert main(['mods', 'add', str(game), str(candidate)]) == 1
    output = capsys.readouterr()
    assert '[missing]' in output.err and 'Missing 2.1' in output.err
    assert '拟添加 New.zip' in output.out
    assert '启用 New.zip' not in output.out
    assert '启用 Pack.zip' in output.out and '启用 Support' in output.out
    assert main(['mods', 'remove', str(game), 'Root']) == 0
    assert '可移除依赖 Support' in capsys.readouterr().out
    assert not (game / 'Mods' / 'New.zip').exists()
    assert path.read_bytes() == before
    assert (game / 'Mods' / 'Pack.zip').is_file()
    assert candidate.is_file()


def test_unsatisfied_resolve_and_unreadable_package_are_visible(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'A.zip', '- Name: A\n  Dependencies: [{Name: B}]\n')
    _zip(mods / 'B.zip', '- Name: B\n  Dependencies: [{Name: A}]\n')
    (mods / 'Bad.zip').write_bytes(b'bad')
    assert main(['mods', 'check', str(game)]) == 2
    err = capsys.readouterr().err
    assert 'Bad.zip' in err and '--skip-unreadable' in err and '[cycle]' not in err
    assert main(['mods', 'check', str(game), '--skip-unreadable']) == 1
    err = capsys.readouterr().err
    assert err.count('警告 已跳过') == 1 and 'Bad.zip' in err and '[cycle]' in err
    output = game / 'session.txt'
    assert main(['mods', 'resolve', str(game), 'Root', '--whitelist', str(output)]) == 2
    assert not output.exists()
    resolve = ['mods', 'resolve', str(game), '--skip-unreadable']
    assert main([*resolve, 'A', '--whitelist', str(output)]) == 1
    assert not output.exists()
    assert main([*resolve, 'Root', '--blacklist', str(output)]) == 0
    assert 'Bad.zip' in output.read_text(encoding='utf-8').splitlines()


def test_zip_prefers_first_manifest_and_directory_prefers_yaml(tmp_path: Path) -> None:
    path = tmp_path / 'Both.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('everest.yml', '- Name: First\n')
        archive.writestr('everest.yaml', '- Name: Second\n')
    (tmp_path / 'everest.yml').write_text('- Name: First\n', encoding='utf-8')
    (tmp_path / 'everest.yaml').write_text('- Name: Second\n', encoding='utf-8')
    first = LocalMod(path).read_manifest()
    second = LocalMod(tmp_path).read_manifest()
    assert first and first[0].name == 'First'
    assert second and second[0].name == 'Second'


@pytest.mark.parametrize('name', ['#Comment', ' padded ', 'a\nb', 'a\rb'])
def test_reject_unrepresentable_list_names(name: str) -> None:
    with pytest.raises(ValueError, match='Cannot represent'):
        render_list([name])


def test_check_explicit_everest_version(game: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _zip(
        game / 'Mods' / 'Core.zip',
        '- Name: New\n  Dependencies: [{Name: EverestCore, Version: 1.5}]\n',
    )
    assert main(['mods', 'check', str(game), '--everest-version', '1.4']) == 1
    err = capsys.readouterr().err
    assert '[version]' in err and 'EverestCore 1.5' in err and '引擎版本 1.4' in err
    assert main(['mods', 'check', str(game), '--everest-version', '1.5']) == 0


def test_skip_is_explicit_and_impact_uses_only_successful_reads(game: Path) -> None:
    mods = game / 'Mods'
    (mods / 'Bad.zip').write_bytes(b'not a zip')
    (mods / 'blacklist.txt').write_text('', encoding='utf-8')
    with pytest.raises(ModScanError) as caught:
        ModManager.from_game_dir(game)
    assert caught.value.stage == ModScanStage.PACKAGE
    assert caught.value.path == mods / 'Bad.zip'
    assert caught.value.__cause__ is caught.value.cause
    errors: list[ModScanError] = []
    manager = ModManager.from_game_dir(game, on_error=errors.append)
    assert [e.path.name for e in errors] == ['Bad.zip']
    assert manager.selection.enabled == ('Other.zip', 'Pack.zip', 'Support')
    assert manager.remove('Root').impact == DepImpact((), ('Support',))
    plan = manager.disable(['Root'], recursive=True)
    assert plan.impact == DepImpact((), ('Support',))
    assert plan.changes.to_disable == ('Pack.zip', 'Support')
    with pytest.raises(ValueError, match='Unknown'):
        manager.remove(['Bad.zip'])


def test_no_list_is_written_when_second_output_would_overwrite_a_file(game: Path) -> None:
    black, white = game / 'new.txt', game / 'already-exists.txt'
    white.write_text('unchanged', encoding='utf-8')
    assert (
        main(
            [
                'mods',
                'resolve',
                str(game),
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


def test_query_declarations_without_requiring_installation_or_activation(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _zip(
        game / 'Mods' / 'New.zip',
        '- Name: New\n  OptionalDependencies: [{Name: Root, Version: 2.0}, {Name: Missing}]\n',
    )
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    assert main(['mods', 'dependencies', str(game), 'New', '-r']) == 0
    assert capsys.readouterr().out == ''
    assert main(['mods', 'dependencies', str(game), 'New', '-r', '--include-optional']) == 0
    assert capsys.readouterr().out.splitlines() == [
        'New.zip New → Root 2.0（可选）',
        'Pack.zip Root → Helper（必需）',
        'New.zip New → Missing（可选）',
    ]
    assert main(['mods', 'dependents', str(game), 'Missing', '--include-optional']) == 0
    assert capsys.readouterr().out.strip() == 'New.zip New → Missing（可选）'
    assert main(['mods', 'dependents', str(game), 'Support', '-r', '--include-optional']) == 0
    assert capsys.readouterr().out.splitlines() == [
        'Pack.zip Root → Helper（必需）',
        'New.zip New → Root 2.0（可选）',
    ]
    assert path.read_bytes() == before


@pytest.mark.parametrize(('action', 'first'), [('dependencies', 'Root'), ('dependents', 'Helper')])
def test_invalid_last_selector_does_not_print_partial_declarations(
    game: Path, capsys: pytest.CaptureFixture[str], action: str, first: str
) -> None:
    assert main(['mods', action, str(game), first, 'file:Absent.zip']) == 2
    output = capsys.readouterr()
    assert not output.out and 'file:Absent.zip' in output.err


def test_addition_distinguishes_new_files_from_existing_switches(game: Path) -> None:
    new = game / 'New.zip'
    _zip(new, '- Name: New\n  Dependencies: [{Name: Root}]\n')
    manager = ModManager.from_game_dir(game)
    addition = manager.add([new])
    assert addition.added == ('New.zip',)
    assert isinstance(addition.plan, ModEnablePlan)
    assert addition.plan.changes.to_enable == ('Pack.zip', 'Support')
    assert addition.plan.selection.enabled == ('New.zip', 'Other.zip', 'Pack.zip', 'Support')
    assert not addition.plan.issues
    assert manager.selection.enabled == ('Other.zip',)
    assert 'New.zip' not in manager.mods


def test_skip_undecodable_disabled_manifest_without_dummy_provider(game: Path) -> None:
    path = game / 'Mods' / 'Support' / 'everest.yml'
    path.write_bytes(b'\xff')
    with pytest.raises(ModScanError) as failure:
        ModManager.from_game_dir(game)
    assert failure.value.disabled and failure.value.stage == ModScanStage.TEXT
    assert failure.value.file_path == path.name
    errors: list[ModScanError] = []
    manager = ModManager.from_game_dir(game, on_error=errors.append)
    assert [(err.stage, err.disabled) for err in errors] == [(ModScanStage.TEXT, True)]
    assert 'Support' not in manager.mods
    assert manager.selection.disabled == ('Pack.zip',)
    assert manager.graph.providers('_dir_Support') == ()
    (issue,) = manager.enable('Root', recursive=True).issues
    assert issue.kind == 'missing' and issue.dependency and issue.dependency.name == 'Helper'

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
    assert manager.mods['Support'].metadata_names == ('_dir_Support',)
    assert manager.mods['Support'].metadata_version == '0.0.0-dummy'
    assert manager.graph.providers('Helper') == ()
    assert next(manager.iter_dependencies('Support'), None) is None
    assert not manager.resolve('Support').issues
    (issue,) = manager.enable('Root', recursive=True).issues
    assert issue.kind == 'missing' and issue.dependency and issue.dependency.name == 'Helper'

    caplog.clear()
    errors: list[ModScanError] = []
    reported = ModManager.from_game_dir(game, on_error=errors.append)
    assert not caplog.records
    assert reported.mods['Support'].manifest == manager.mods['Support'].manifest
    assert [(err.stage, err.disabled) for err in errors] == [(ModScanStage.MANIFEST, True)]
    assert errors[0].file_path == path.name

    def abort(error: ModScanError) -> None:
        raise ValueError('Rejected fallback') from error

    with pytest.raises(ValueError, match='Rejected fallback') as caught:
        ModManager.from_game_dir(game, on_error=abort)
    assert isinstance(caught.value.__cause__, ModScanError)


def test_scan_failure_prevents_write_even_when_load_issues_allowed(game: Path) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    before = path.read_bytes()
    (game / 'Mods' / 'Bad.zip').write_bytes(b'bad')
    args = ['mods', 'enable', str(game), 'Root', '-r', '--apply', '--allow-issues']
    assert main(args) == 2
    assert path.read_bytes() == before
    assert main([*args, '--skip-unreadable']) == 0
    assert path.read_bytes() == b'\xef\xbb\xbf# Keep\r\nstale.zip'


def test_add_handles_scan_errors_at_the_input_boundary(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad, good = game / 'Broken.zip', game / 'Good.zip'
    bad.write_bytes(b'not a ZIP')
    _zip(good, '- Name: Good\n')
    manager = ModManager.from_game_dir(game)
    with pytest.raises(ModScanError) as caught:
        manager.add([bad, good])
    assert caught.value.path == bad
    errors: list[ModScanError] = []
    addition = manager.add([bad, good], on_error=errors.append)
    assert [e.path for e in errors] == [bad]
    assert addition.added == ('Good.zip',)
    assert not addition.plan.issues
    args = ['mods', 'add', str(game), str(bad), str(good)]
    assert main(args) == 2
    capsys.readouterr()
    assert main([*args, '--skip-unreadable']) == 0
    output = capsys.readouterr()
    assert 'Broken.zip' in output.err and 'Broken.zip' not in output.out
    assert '拟添加 Good.zip' in output.out


def test_manifest_only_keeps_packages_with_no_manifest(game: Path) -> None:
    (game / 'Mods' / 'Loose').mkdir()
    manager = ModManager.from_game_dir(game)
    assert manager.mods['Loose'].metadata_name == '_dir_Loose'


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
    assert not addition.plan.issues
    assert len(errors) == 1 and errors[0].stage == ModScanStage.MANIFEST
    assert main(['mods', 'add', str(game), str(path), *extra]) == 0
    output = capsys.readouterr()
    assert f'拟添加 {path.name}' in output.out
    assert output.err.count('警告') == 1 and 'dummy' in output.err and '已跳过' not in output.err

    (game / 'Mods' / path.name).write_bytes(path.read_bytes())
    assert main(['mods', 'list', str(game), *extra]) == 0
    listing = capsys.readouterr()
    assert f'启用 {path.name} _zip_v1.1-IllusionBSide 0.0.0-dummy' in listing.out
    assert listing.err.count('警告') == 1 and '已跳过' not in listing.err
    white, black = game / 'enabled.txt', game / 'disabled.txt'
    assert (
        main(
            [
                'mods',
                'resolve',
                str(game),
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
    assert main(['mods', 'disable', str(game), path.name, '--apply', *extra]) == 0
    assert (
        path.name in (game / 'Mods' / 'blacklist.txt').read_text(encoding='utf-8-sig').splitlines()
    )


def test_inventory_is_complete_but_cannot_replace_content_scan(game: Path) -> None:
    from berries import GameInstallation
    from berries.game.mods import InstalledMod

    scanner = ModScanner(game)
    inventory = scanner.scan_manifests()
    assert all(type(mod) is InstalledMod for mod in inventory.mods)
    assert [mod.is_archive for mod in inventory.mods] == [True, True, False]
    manager = ModManager.from_inventory(inventory)
    assert manager.selection.disabled == ('Pack.zip', 'Support')
    assert manager.mods['Support'] is inventory.mods[-1]
    with pytest.raises(TypeError, match='content scan'):
        GameInstallation(game).load_catalog(inventory)  # pyright: ignore[reportArgumentType]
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
    assert manager.add([]).plan.selection == manager.selection
    assert manager.add([]).plan.issues == manager.check().issues


def test_solver_conflict_is_not_an_applicable_plan(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'X.zip', '- Name: X\n  Dependencies: [{Name: Helper, Version: 2.0}]\n')
    _zip(mods / 'V2.zip', '- Name: Helper\n  Version: 2.0\n')
    path = mods / 'blacklist.txt'
    path.write_text('X.zip\nV2.zip\nSupport\nPack.zip\n', encoding='utf-8')
    before = path.read_bytes()
    args = ['mods', 'enable', str(game), 'Root', 'X', '-r', '--apply', '--allow-issues']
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
    assert caught.value.path == path and caught.value.file_path == 'everest.yaml'
    args = ['mods', 'list', str(game)]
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
    assert main(['mods', 'enable', str(game), 'Root', '-r', '--apply']) == 2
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
    enable = ModManager.enable

    def enable_with_intervening_edit(
        manager: ModManager,
        targets: Iterable[str],
        *,
        recursive: bool = False,
        include_optional: bool = False,
        max_cycle_rounds: int | None = None,
    ) -> ModEnablePlan:
        plan = enable(
            manager,
            targets,
            recursive=recursive,
            include_optional=include_optional,
            max_cycle_rounds=max_cycle_rounds,
        )
        path.write_bytes(b'# New comment\r\nPack.zip\r\nOther.zip\r\n')
        return plan

    monkeypatch.setattr(ModManager, 'enable', enable_with_intervening_edit)
    assert main(['mods', 'enable', str(game), 'Root', '-r', '--apply']) == 0
    assert path.read_bytes() == b'# New comment\r\nOther.zip\r\n'
    assert samestat(before, path.stat())
    assert ModManager.from_game_dir(game).selection.disabled == ('Other.zip',)


def test_disable_creates_missing_blacklist_only_on_apply(tmp_path: Path) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    _zip(mods / 'Map.zip', '- Name: Map\n')
    path = mods / 'blacklist.txt'
    args = ['mods', 'disable', str(tmp_path), 'Map']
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
    assert main(['mods', 'enable', str(game), 'Root', '-r', '--apply']) == 2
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
    args = ['mods', 'gaps', str(game)]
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


def test_explicit_conflict_is_advisory_for_checks_and_required_for_export(
    game: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = game / 'Mods' / 'blacklist.txt'
    path.write_bytes(b'')
    conflict = ['--conflict', 'Root', 'Other']
    assert main(['mods', 'check', str(game), *conflict]) == 0
    assert '警告 Root 与 Other' in capsys.readouterr().err
    args = ['mods', 'resolve', str(game), 'Root', *conflict]
    out = game / 'chosen.txt'
    assert main([*args, '--keep-enabled', 'Other', '--whitelist', str(out)]) == 1
    assert '[conflict]' in capsys.readouterr().err and not out.exists()
    assert main([*args, '--keep-disabled', 'Support', '--whitelist', str(out)]) == 1
    assert '指定禁用 Support' in capsys.readouterr().err and not out.exists()
    assert main([*args, '--keep-disabled', 'Other', '--whitelist', str(out)]) == 0
    assert out.read_text(encoding='utf-8').splitlines() == ['Pack.zip', 'Support']
    assert path.read_bytes() == b''


def test_combined_conflict_names_the_excluded_candidate_and_the_duplicate_pair(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mods = game / 'Mods'
    _zip(mods / 'One.zip', '- Name: A\n')
    _zip(mods / 'Two.zip', '- Name: A\n- Name: Shared\n')
    _zip(mods / 'Other.zip', '- Name: B\n- Name: Shared\n')
    args = ['mods', 'resolve', str(game), 'A', 'file:Other.zip', '--keep-disabled', 'file:One.zip']
    assert main(args) == 1
    error = capsys.readouterr().err
    assert '[conflict] 以下条件无法同时满足' in error
    lines = error.splitlines()
    assert any(line.startswith('  请求启用 A') for line in lines)
    assert '  指定禁用 One.zip' in lines
    assert '  请求启用 file:Other.zip' in lines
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
        str(game),
        'A',
        'file:Other.zip',
        '--keep-disabled',
        'file:One.zip',
        '--conflict',
        'Shared',
        'B',
    ]
    assert main(args) == 1
    error = capsys.readouterr().err
    assert error.count('Shared 与 B 同时启用') == 1
    assert '请求启用 A' in error and '请求启用 file:Other.zip' in error
    assert '指定禁用 One.zip' in error and 'Two.zip' in error


def test_explicit_optional_activation_requires_recursive_mode(game: Path) -> None:
    _zip(game / 'Mods' / 'Pack.zip', '- Name: Root\n  OptionalDependencies: [{Name: Helper}]\n')
    args = ['mods', 'enable', str(game), 'Root', '--include-optional', '--apply']
    assert main(args) == 2
    assert ModManager.from_game_dir(game).selection.disabled == ('Pack.zip', 'Support')
    assert main([*args, '-r']) == 0
    assert not ModManager.from_game_dir(game).selection.disabled


def test_cycle_summary_follows_real_declarations(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _zip(game / 'Mods' / 'A.zip', '- Name: A\n  Dependencies: [{Name: B}]\n')
    _zip(game / 'Mods' / 'B.zip', '- Name: B\n  Dependencies: [{Name: A}]\n')
    assert main(['mods', 'resolve', str(game), 'A']) == 1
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
    blacklist = mods / 'blacklist.txt'
    original = b'New.zip\nOld.zip\nB.zip\n'
    blacklist.write_bytes(original)
    whitelist = game / 'on.txt'
    resolve = ['mods', 'resolve', str(game), 'A', '--whitelist', str(whitelist)]
    enable = ['mods', 'enable', str(game), 'A', '--apply', '--allow-issues']
    add = ['mods', 'add', str(game), str(game / 'Map.zip')]
    for args in (resolve, [*enable, '-r'], add):
        assert main([*args, '--max-cycle-rounds', '1']) == 1
        error = capsys.readouterr().err
        assert '[limit]' in error and '--max-cycle-rounds' in error and '[conflict]' not in error
    assert main([*resolve, '--max-cycle-rounds', '0']) == 2
    assert main([*enable, '--max-cycle-rounds', '2']) == 2
    assert not whitelist.exists() and blacklist.read_bytes() == original
    assert main([*resolve, '--max-cycle-rounds', '2']) == 0
    assert whitelist.read_text(encoding='utf-8') == 'Old.zip\n'
    assert main([*add, '--max-cycle-rounds', '2']) == 0
    assert not (mods / 'Map.zip').exists() and blacklist.read_bytes() == original
    assert main([*enable, '-r', '--max-cycle-rounds', '2']) == 0
    assert blacklist.read_bytes() == b'New.zip\nB.zip\n'
