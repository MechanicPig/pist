import json
import logging
import os
import shutil
from collections.abc import Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from collex import FrozenCaseFoldDict
from pydantic import TypeAdapter, ValidationError

import berries.filesystem as fs
from berries import GameInstallation, LocalMod
from berries.game.content import BadContentEntry, ContentPath, open_root
from berries.game.everest import ModMetadata, Version
from berries.game.maps import MapFilePath, ModMap, VanillaMap
from berries.game.mod_scan import (
    ModScanError,
    ModScanner,
    ModScanProgress,
    ModScanStage,
    ScannedMod,
)
from berries.game.mods import ModManager, is_mod_dependency, parse_manifest

MOD_SCAN_GAME_DATA_DIR = Path(__file__).parent / 'data' / 'mod_scan_game'


@pytest.mark.parametrize('archive', [False, True])
def test_scan_keeps_raw_references_and_reports_decode_errors(
    tmp_path: Path,
    archive: bool,
) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    package = mods_dir / ('example.zip' if archive else 'example')
    files = {
        'everest.yaml': b'- Name: Example\n  Version: 1.0.0\n',
        'Dialog/English.txt': b'\xff',
        'Dialog/French.txt': b'TITLE={+TITLE}',
        'Dialog/Japanese.txt': b'TITLE=Kept',
    }
    if archive:
        with ZipFile(package, 'w') as output:
            for name, data in files.items():
                output.writestr(name, data)
    else:
        (package / 'Dialog').mkdir(parents=True)
        for name, data in files.items():
            (package / name).write_bytes(data)
    failures: list[ModScanError] = []
    report = ModScanner(tmp_path, on_error=failures.append).scan()
    assert {lang: entries.casefolded for lang, entries in report.mods[0].dialogs.items()} == {
        'fr': {'title': '{+TITLE}'},
        'ja': {'title': 'Kept'},
    }
    assert len(failures) == 1
    error = failures[0]
    assert error.path == package
    assert error.file_path == 'Dialog/English.txt'
    assert error.stage == ModScanStage.DIALOG
    assert isinstance(error.cause, UnicodeDecodeError)


def materialize_mod_scan_game(destination: Path) -> Path:
    """Materialize the readable Mod scanner fixture under ``destination``."""
    game_dir = destination / 'Celeste'
    mods_dir = game_dir / 'Mods'
    mods_dir.mkdir(parents=True)
    shutil.copy2(MOD_SCAN_GAME_DATA_DIR / 'blacklist.txt', mods_dir / 'blacklist.txt')
    for source in (MOD_SCAN_GAME_DATA_DIR / 'archives').iterdir():
        with ZipFile(mods_dir / source.name, 'w', compression=ZIP_DEFLATED) as archive:
            for path in source.rglob('*'):
                if path.is_file():
                    archive.write(path, path.relative_to(source).as_posix())
    for source in (MOD_SCAN_GAME_DATA_DIR / 'directories').iterdir():
        shutil.copytree(source, mods_dir / source.name)
    return game_dir


def _paths(*values: str) -> tuple[ContentPath, ...]:
    return tuple(ContentPath(value) for value in values)


def test_map_path_requires_a_maps_bin_content_path() -> None:
    map_info = TypeAdapter(MapFilePath).validate_python(r'Maps\Test\Map.bin')

    assert map_info == ContentPath('Maps/Test/Map.bin')
    assert isinstance(map_info, ContentPath)
    with pytest.raises(ValidationError):
        TypeAdapter(MapFilePath).validate_python('Dialog/Test.txt')


def test_map_path_internal_construction_uses_a_content_path() -> None:
    path = ContentPath('Maps/Test/Map.bin')
    map_info = VanillaMap(path, Path('Content'))

    assert map_info.file_path is path
    assert map_info.campaign_dir == ContentPath('Maps/Test')


def test_map_path_accepts_external_json_paths() -> None:
    map_info = TypeAdapter(MapFilePath).validate_json(json.dumps(r'Maps\Test\Map.bin'))

    assert isinstance(map_info, ContentPath)
    assert map_info == ContentPath('Maps/Test/Map.bin')


@pytest.mark.parametrize('path', ['Maps/Test/Map.BIN', 'Dialog/Test.bin', 'Map.bin'])
def test_map_path_validates_both_typed_and_external_paths(path: str) -> None:
    with pytest.raises(ValidationError) as typed_error:
        TypeAdapter(MapFilePath).validate_python(ContentPath(path))
    with pytest.raises(ValidationError) as external_error:
        TypeAdapter(MapFilePath).validate_python(path)

    assert typed_error.value.errors()[0]['loc'] == ()
    assert external_error.value.errors()[0]['loc'] == ()


def write_zip_mod(
    mods_dir: Path, filename: str, manifest_name: str, *, collab_id: str | None = None
) -> None:
    with ZipFile(mods_dir / filename, 'w') as archive:
        archive.writestr(
            'everest.yaml',
            f'- Name: {manifest_name}\n  Version: 1.2.3\n  Dependencies:\n'
            '    - Name: RequiredDependency\n      Version: 1.0\n'
            '  OptionalDependencies:\n'
            '    - Name: OptionalDependency\n      Version: 2.0\n',
        )
        archive.writestr('Maps/Test/0_Map.bin', b'map data')
        archive.writestr(
            'Dialog/English.txt',
            'Test_0_Map=English Map\n'
            'Test_0_Map_author=by Alice\n'
            'Test_0_Map_collabcreditstags=Beginner\n',
        )
        archive.writestr('Dialog/Simplified Chinese.txt', 'Test_0_Map=中文地图\n')
        if collab_id is not None:
            archive.writestr('CollabUtils2CollabID.txt', f'{collab_id}\n')


def test_scanner_reads_enabled_zip_and_directory_mods(tmp_path: Path) -> None:
    scanner = ModScanner(materialize_mod_scan_game(tmp_path))
    progress: list[ModScanProgress] = []
    report = scanner.scan(on_progress=progress.append)

    assert [mod.metadata_name for mod in report.mods] == ['EnabledZip', 'DirectoryMod']
    assert [snapshot.mod for snapshot in report.mods] == [
        LocalMod(Path(report.mods_dir) / 'enabled.zip'),
        LocalMod(Path(report.mods_dir) / 'DirectoryMod'),
    ]
    assert report.disabled_filenames == ('disabled.zip',)
    assert report.disabled_mod_names == ('DisabledZip',)
    assert tuple(report.mods[0].map_files) == _paths('Maps/Test/0_Map.bin')
    assert tuple(report.mods[1].map_files) == _paths('Maps/Directory/0-Map.bin')
    assert report.mods[0].collab_id == 'TestCollab'
    assert isinstance(report.mods[0].dialogs, frozendict)
    assert isinstance(report.mods[0].dialogs['en'], FrozenCaseFoldDict)
    assert report.mods[0].dialogs['en']['TEST_0_MAP'] == 'English Map'
    with pytest.raises(ValidationError, match='frozen_instance'):
        report.mods[0].map_files = ()  # pyright: ignore[reportAttributeAccessIssue]
    assert {lang: entries.casefolded for lang, entries in report.mods[0].dialogs.items()} == {
        'en': {
            'test_0_map': 'English Map',
            'test_0_map_author': 'by Alice',
            'test_0_map_collabcreditstags': 'Beginner',
        },
        'zh-cn': {'test_0_map': '中文地图'},
    }
    assert next(report.mods[0].iter_dependencies()).name == 'RequiredDependency'
    assert next(report.mods[0].iter_optional_dependencies()).version == Version.parse('2.0')
    assert progress[0] == ModScanProgress(0, 3)
    assert [event.path.name for event in progress[1:] if event.path is not None] == [
        'disabled.zip',
        'enabled.zip',
        'DirectoryMod',
    ]
    assert [event.completed for event in progress] == [0, 1, 2, 3]
    assert progress[1].disabled

    exported = json.loads(report.model_dump_json())
    assert exported['mods'] == [mod.model_dump(mode='json') for mod in report.mods]
    for snapshot, item in zip(report.mods, exported['mods'], strict=True):
        assert 'source' not in item and 'mod' not in item
        assert item['path'] == str(snapshot.mod.path)
        assert item['filename'] == snapshot.mod.filename == snapshot.mod.path.name
    assert exported['mods'][0]['map_files'] == ['Maps/Test/0_Map.bin']
    assert exported['mods'][0]['dialogs']['en']['test_0_map'] == 'English Map'


def test_snapshot_keeps_scan_facts_when_the_package_changes(tmp_path: Path) -> None:
    package = tmp_path / 'Example.zip'
    write_zip_mod(tmp_path, package.name, 'First')
    snapshot = ModScanner(tmp_path, dialog_languages=('en',)).read_mod(package)
    assert snapshot is not None
    inventory = snapshot.model_dump(mode='json')
    assert inventory['filename'] == package.name
    assert inventory['path'] == str(package)
    assert ScannedMod.model_validate(inventory) == snapshot
    assert set(inventory['dialogs']) == {'en'}

    with ZipFile(package, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Second')
        archive.writestr('Dialog/English.txt', 'Test_0_Map=Updated')
        archive.writestr('Maps/Test/0_Map.bin', b'updated map')
    assert (manifest := snapshot.mod.read_manifest()) and manifest[0].name == 'Second'
    assert snapshot.mod.dialogs['en']['Test_0_Map'] == 'Updated'
    map_file = ModMap(snapshot.map_files[0], snapshot.mod)
    assert map_file.mod is snapshot.mod
    with map_file.open() as stream:
        assert stream.read() == b'updated map'

    package.rename(tmp_path / 'Moved.zip')
    assert snapshot.metadata_name == 'First'
    assert snapshot.dialogs['en']['Test_0_Map'] == 'English Map'
    assert json.loads(snapshot.model_dump_json()) == inventory
    with pytest.raises(ValueError) as caught, map_file.open():
        pytest.fail('Opened a missing package')
    assert isinstance(caught.value.__cause__, FileNotFoundError)
    assert caught.value.__cause__.filename == str(package)


@pytest.mark.parametrize('read_dialogs', (False, True))
def test_scanner_all_packages_controls_dialog_reads_independently(
    tmp_path: Path, read_dialogs: bool
) -> None:
    game_dir = materialize_mod_scan_game(tmp_path)
    with ZipFile(game_dir / 'Mods' / 'disabled.zip', 'a') as archive:
        archive.writestr('Dialog/English.txt', 'TITLE=Disabled')
    enabled = ModScanner(game_dir).scan(read_dialogs=read_dialogs)
    all_mods = ModScanner(game_dir).scan(include_disabled=True, read_dialogs=read_dialogs)
    assert [mod.filename for mod in enabled.mods] == ['enabled.zip', 'DirectoryMod']
    assert [mod.filename for mod in all_mods.mods] == [
        'disabled.zip',
        'enabled.zip',
        'DirectoryMod',
    ]
    assert all_mods.disabled_mod_names == enabled.disabled_mod_names == ('DisabledZip',)
    assert [mod.filename for mod in all_mods.enabled_mods] == [mod.filename for mod in enabled.mods]
    assert bool(all_mods.mods[0].dialogs) == read_dialogs
    assert bool(all_mods.mods[1].dialogs) == read_dialogs
    assert all_mods.mods[2].dialogs == {}


def test_scanner_callbacks_can_abort_and_own_their_diagnostics(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    target = mods_dir / 'broken.zip'
    target.write_bytes(b'Not a ZIP')

    def abort(error: ModScanError) -> None:
        assert error.stage == ModScanStage.PACKAGE
        raise PermissionError('Callback stopped scan')

    with pytest.raises(PermissionError, match='Callback stopped scan'):
        ModScanner(tmp_path, on_error=abort).scan()
    failures: list[ModScanError] = []
    scanner = ModScanner(tmp_path, on_error=failures.append)
    first = scanner.scan()
    assert len(failures) == 1
    assert 'warnings' not in first.model_dump()
    with ZipFile(target, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Fixed\n')
    second = scanner.scan()
    assert second.mods[0].metadata_name == 'Fixed'
    assert 'warnings' not in second.model_dump()
    assert len(failures) == 1

    def stop_progress(progress: ModScanProgress) -> None:
        if progress.completed:
            raise RuntimeError('Progress stopped scan')

    with pytest.raises(RuntimeError, match='Progress stopped scan'):
        scanner.scan(on_progress=stop_progress)


def test_scanner_can_read_one_package_outside_game_mods_directory(tmp_path: Path) -> None:
    with ZipFile(tmp_path / 'single.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Single\n')
    mod = ModScanner(tmp_path / 'NotAnInstallation').read_mod(tmp_path / 'single.zip')
    assert mod is not None and mod.metadata_name == 'Single'


def test_installation_scan_exposes_scope_and_callbacks(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    with ZipFile(mods_dir / 'disabled.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Disabled\n')
        archive.writestr('Dialog/English.txt', b'\xff')
    (mods_dir / 'blacklist.txt').write_text('disabled.zip', encoding='utf-8')
    failures: list[ModScanError] = []
    progress: list[ModScanProgress] = []
    report = GameInstallation(tmp_path).scan_mods(
        include_disabled=True, on_error=failures.append, on_progress=progress.append
    )
    assert len(report.mods) == 1
    assert report.enabled_mods == ()
    assert failures[0].stage == ModScanStage.DIALOG and failures[0].disabled
    assert progress[-1].completed == 1 and progress[-1].disabled
    failures.clear()
    GameInstallation(tmp_path).scan_mods(
        include_disabled=True, read_dialogs=False, on_error=failures.append
    )
    assert failures == []


@pytest.mark.parametrize('include_disabled', [False, True])
def test_disabled_packages_keep_filenames_independently_of_shared_or_missing_metadata(
    tmp_path: Path, include_disabled: bool
) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    write_zip_mod(mods, 'First.zip', 'Shared')
    (mods / 'Empty').mkdir()
    (mods / 'Second').mkdir()
    (mods / 'Second/everest.yaml').write_text('- Name: Shared\n- Name: Another\n', encoding='utf-8')
    (mods / 'blacklist.txt').write_text('Second\nFirst.zip\nEmpty\n', encoding='utf-8')
    report = ModScanner(tmp_path).scan(include_disabled=include_disabled)
    assert report.disabled_filenames == ('First.zip', 'Empty', 'Second')
    assert report.disabled_mod_names == ('_dir_Empty', 'Another', 'Shared')
    assert report.enabled_mods == ()


def test_skip_disabled_metadata_preserves_disabled_filenames_and_progress(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    (mods_dir / 'blacklist.txt').write_text('Disabled.zip\n', encoding='utf-8')
    (mods_dir / 'Disabled.zip').write_bytes(b'not a ZIP')
    progress: list[ModScanProgress] = []
    scanner = ModScanner(tmp_path)

    report = scanner.scan(read_disabled_metadata=False, on_progress=progress.append)

    assert report.disabled_filenames == ('Disabled.zip',)
    assert report.disabled_mod_names == ()
    assert report.mods == ()
    assert progress[-1] == ModScanProgress(1, 1, mods_dir / 'Disabled.zip', disabled=True)
    with pytest.raises(ModScanError) as caught:
        scanner.scan()
    assert caught.value.stage == ModScanStage.PACKAGE and caught.value.disabled


def test_scanner_keeps_a_map_that_is_also_a_zip_directory_prefix(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: 1.0.0\n')
        archive.writestr('Maps/Pack.bin', b'outer-map')
        archive.writestr('Maps/Pack.bin/A.bin', b'inner-map')
    mod = ModScanner(tmp_path).read_mod(archive_path)
    assert mod is not None
    assert tuple(mod.map_files) == _paths('Maps/Pack.bin', 'Maps/Pack.bin/A.bin')


@pytest.mark.parametrize('archive', [False, True])
def test_scanner_silently_ignores_hidden_resources_but_not_hidden_mod_roots(
    tmp_path: Path, archive: bool, caplog: pytest.LogCaptureFixture
) -> None:
    files = {
        'everest.yaml': '- Name: Example\n  Version: 1.0.0\n',
        'Maps/Visible/A.bin': 'map',
        'Maps/Visible/A.extra.bin': 'map',
        'Maps/.hidden/A.bin': 'ignored',
        'Maps/Visible/.nested/A.bin': 'ignored',
        'Maps/Visible/.hidden.bin': 'ignored',
        'Dialog/.English.txt': 'TITLE=Ignored',
        'Dialog/.hidden/English.txt': 'TITLE=Ignored',
        'Dialog/English.txt': 'TITLE=Kept',
    }
    path = tmp_path / ('.Example.zip' if archive else '.Example')
    if archive:
        with ZipFile(path, 'w') as output:
            for name, value in files.items():
                output.writestr(name, value)
            output.writestr('Maps/.hidden//Invalid.bin', 'ignored')
            output.writestr('Maps/.hidden/../Invalid.bin', 'ignored')
    else:
        for name, value in files.items():
            target = path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(value, encoding='utf-8')
    caplog.set_level(logging.INFO, logger='berries.game.mod_scan')
    snapshot = ModScanner(tmp_path).read_mod(path)
    assert snapshot is not None
    assert set(snapshot.map_files) == set(_paths('Maps/Visible/A.bin', 'Maps/Visible/A.extra.bin'))
    assert {lang: entries.casefolded for lang, entries in snapshot.dialogs.items()} == {
        'en': {'title': 'Kept'}
    }
    assert caplog.records == []
    # The generic content tree still exposes hidden entries; only loading filters them.
    with snapshot.mod.open_root() as root:
        assert (root / 'Maps/.hidden/A.bin').is_file()


def test_scanner_reports_dot_segments_as_info_and_repeated_separators_as_warning(
    tmp_path: Path,
) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    write_zip_mod(mods_dir, 'valid.zip', 'Valid')
    with ZipFile(mods_dir / 'valid.zip', 'a') as archive:
        archive.writestr('../unrelated.txt', 'ignored')
        archive.writestr('Maps/./Ignored.bin', b'ignored')
        archive.writestr('Maps/Test//Ignored.bin', b'ignored')
        archive.writestr('Maps/.hidden//Ignored.bin', b'ignored')
        archive.writestr('Maps/.hidden/../Ignored.bin', b'ignored')

    failures: list[ModScanError] = []
    notices: list[tuple[Path, str, str, bool]] = []

    def notice(path: Path, raw: str, severity: str, disabled: bool) -> None:
        notices.append((path, raw, severity, disabled))

    report = ModScanner(
        tmp_path / 'Celeste', on_error=failures.append, on_path_notice=notice
    ).scan()

    assert [mod.metadata_name for mod in report.mods] == ['Valid']
    assert tuple(report.mods[0].map_files) == _paths('Maps/Test/0_Map.bin')
    assert failures == []
    assert [(raw, severity) for _, raw, severity, _ in notices] == [
        ('../unrelated.txt', 'info'),
        ('Maps/./Ignored.bin', 'info'),
        ('Maps/Test//Ignored.bin', 'warning'),
    ]
    assert all(path.name == 'valid.zip' and not disabled for path, _, _, disabled in notices)


def test_default_path_notices_use_logging_levels_without_aborting_scan(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    archive_path = tmp_path / 'Example.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: 1.0.0\n')
        archive.writestr('Maps/./Ignored.bin', b'ignored')
        archive.writestr('Maps/Pack//Ignored.bin', b'ignored')
    caplog.set_level(logging.INFO, logger='berries.game.mod_scan')
    mod = ModScanner(tmp_path).read_mod(archive_path)
    assert mod is not None and mod.map_files == ()
    assert [record.levelno for record in caplog.records] == [logging.INFO, logging.WARNING]


def test_path_notice_callback_failure_propagates_and_closes_zip(tmp_path: Path) -> None:
    archive_path = tmp_path / 'Example.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: 1.0.0\n')
        archive.writestr('Maps/./Ignored.bin', b'ignored')

    def reject(path: Path, raw: str, severity: str, disabled: bool) -> None:
        raise PermissionError('notice rejected')

    with pytest.raises(PermissionError, match='notice rejected'):
        ModScanner(tmp_path, on_path_notice=reject).read_mod(archive_path)
    archive_path.unlink()


def test_scanner_preserves_all_metadata_entries_for_one_pkg(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'bundle.zip', 'w') as archive:
        archive.writestr(
            'everest.yaml',
            '- Name: Primary\n'
            '  Version: 1.0.0\n'
            '  Dependencies:\n'
            '    - Name: PrimaryDependency\n'
            '- Name: Secondary\n'
            '  Version: 2.0.0\n'
            '  DLL: bin/Secondary.dll\n'
            '  Dependencies:\n'
            '    - Name: SecondaryDependency\n',
        )
    with ZipFile(mods_dir / 'disabled-bundle.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: DisabledPrimary\n- Name: DisabledSecondary\n')
    (mods_dir / 'blacklist.txt').write_text('disabled-bundle.zip\n', encoding='utf-8')

    report = ModScanner(tmp_path / 'Celeste').scan()

    assert len(report.mods) == 1
    mod = report.mods[0]
    assert mod.metadata_name == 'Primary'
    assert mod.metadata_version == '1.0.0'
    assert [metadata.name for metadata in mod.manifest] == ['Primary', 'Secondary']
    assert mod.manifest[1].dll == 'bin/Secondary.dll'
    assert [dependency.name for dependency in mod.iter_dependencies()] == [
        'PrimaryDependency',
        'SecondaryDependency',
    ]
    assert report.disabled_mod_names == ('DisabledPrimary', 'DisabledSecondary')


def test_scanner_matches_everest_whitelist_and_temporary_blacklist(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    for filename in ('enabled.zip', 'blacklisted.zip', 'other.zip'):
        with ZipFile(mods_dir / filename, 'w') as archive:
            archive.writestr('everest.yaml', f'- Name: {filename}\n')
    (mods_dir / 'blacklist.txt').write_text('blacklisted.zip\n', encoding='utf-8')
    (mods_dir / 'session-blacklist.txt').write_text('enabled.zip\n', encoding='utf-8')
    (mods_dir / 'session-whitelist.txt').write_text('blacklisted.zip\n', encoding='utf-8')

    scanner = ModScanner(
        tmp_path / 'Celeste',
        whitelist_path=Path('session-whitelist.txt'),
        temporary_blacklist_path=Path('session-blacklist.txt'),
    )
    report = scanner.scan()

    assert [mod.filename for mod in report.mods] == [
        'blacklisted.zip',
        'other.zip',
    ]
    assert report.disabled_filenames == ('enabled.zip',)

    full_override = ModScanner(
        tmp_path / 'Celeste',
        whitelist_path=Path('session-whitelist.txt'),
        temporary_blacklist_path=Path('session-blacklist.txt'),
        whitelist_full_override=True,
    ).scan()

    assert [mod.filename for mod in full_override.mods] == ['blacklisted.zip']
    assert full_override.disabled_filenames == (
        'enabled.zip',
        'other.zip',
    )


def test_scanner_matches_everest_platform_and_archive_case_rules(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'archive.zip', 'w') as archive:
        archive.writestr('EVEREST.YAML', '- Name: Archive\n')
    uppercase_zip = mods_dir / 'uppercase.ZIP'
    uppercase_zip.write_bytes(b'')

    directory = mods_dir / 'directory'
    directory.mkdir()
    (directory / 'EVEREST.YAML').write_text('- Name: Directory\n', encoding='utf-8')

    with open_root(mods_dir / 'archive.zip') as mod_path:
        assert (mod_path / 'EVEREST.YAML').is_file()
        assert not (mod_path / 'everest.yaml').exists()
    report = ModScanner(tmp_path / 'Celeste').scan()
    directory_name = 'Directory' if (directory / 'everest.yaml').is_file() else '_dir_directory'
    assert [(mod.filename, mod.metadata_name) for mod in report.mods] == [
        ('archive.zip', '_zip_archive'),
        ('directory', directory_name),
    ]
    with pytest.raises(BadContentEntry), open_root(uppercase_zip):
        pytest.fail('An uppercase ZIP extension must be rejected')


def test_scanner_requires_everests_exact_virtual_bin_extension(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    write_zip_mod(mods_dir, 'extension.zip', 'Extension')
    with ZipFile(mods_dir / 'extension.zip', 'a') as archive:
        archive.writestr('Maps/Test/Ignored.BIN', b'map data')

    report = ModScanner(tmp_path / 'Celeste').scan()

    assert tuple(report.mods[0].map_files) == _paths('Maps/Test/0_Map.bin')


def test_scanner_lists_disabled_root_map_mods_without_reading_dialog(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'root-map.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: RootMap\n')
        archive.writestr('Maps/RootMap.bin', b'map data')
    (mods_dir / 'blacklist.txt').write_text('root-map.zip\n', encoding='utf-8')

    mods = ModScanner(tmp_path / 'Celeste').scan(include_disabled=True, read_dialogs=False).mods

    assert [(mod.metadata_name, tuple(mod.map_files), mod.dialogs) for mod in mods] == [
        ('RootMap', _paths('Maps/RootMap.bin'), {})
    ]


def test_scanner_keeps_enabled_root_maps_outside_campaigns(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'root-map.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: RootMap\n')
        archive.writestr('Maps/RootMap.bin', b'map data')

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert tuple(mod.map_files) == _paths('Maps/RootMap.bin')


def test_scanner_preserves_yaml_name_and_version_as_text(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'version.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: 123\n  Version: 1.20\n')

    report = ModScanner(tmp_path / 'Celeste').scan()

    assert report.mods[0].metadata_name == '123'
    assert report.mods[0].metadata_version == '1.20'


def test_scanner_falls_back_to_everest_yml_manifest(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'fallback.zip', 'w') as archive:
        archive.writestr('everest.yml', '- Name: Fallback\n')
    with ZipFile(mods_dir / 'preferred.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Preferred\n')
        archive.writestr('everest.yml', '- Name: Fallback\n')

    report = ModScanner(tmp_path / 'Celeste').scan()

    assert [mod.metadata_name for mod in report.mods] == ['Fallback', 'Preferred']


def test_manifest_directory_does_not_hide_fallback_file(tmp_path: Path) -> None:
    package = tmp_path / 'Mods' / 'Pack'
    (package / 'everest.yaml').mkdir(parents=True)
    (package / 'everest.yml').write_text('- Name: Fallback\n', encoding='utf-8')
    assert ModScanner(tmp_path).scan_manifests().mods[0].metadata_name == 'Fallback'


@pytest.mark.parametrize('has_file', [False, True])
def test_collab_id_ignores_implicit_zip_directory(tmp_path: Path, has_file: bool) -> None:
    package = tmp_path / 'Pack.zip'
    with ZipFile(package, 'w') as archive:
        archive.writestr('CollabUtils2CollabID.txt/asset', '')
        if has_file:
            archive.writestr('CollabUtils2CollabID.txt', 'ID')
    assert LocalMod(package).read_collab_id() == ('ID' if has_file else None)


def test_scanner_warns_and_skips_an_undecodable_manifest(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'broken.zip', 'w') as archive:
        archive.writestr('everest.yaml', b'\xb1')
    with ZipFile(mods_dir / 'working.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Working\n')

    failures: list[ModScanError] = []
    report = ModScanner(tmp_path / 'Celeste', on_error=failures.append).scan()

    assert [mod.metadata_name for mod in report.mods] == ['Working']
    assert len(failures) == 1
    assert isinstance(failures[0].cause, UnicodeDecodeError)
    assert failures[0].stage == ModScanStage.TEXT
    assert failures[0].file_path == 'everest.yaml'
    with pytest.raises(ModScanError) as raised:
        ModScanner(tmp_path / 'Celeste').scan()
    assert raised.value.__cause__ is raised.value.cause


def test_scanner_warns_but_keeps_a_disabled_mod_with_invalid_metadata(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'broken.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Broken\n  Version: 1\n')
    with ZipFile(mods_dir / 'working.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Working\n')
    (mods_dir / 'blacklist.txt').write_text('broken.zip\n', encoding='utf-8')

    failures: list[ModScanError] = []
    report = ModScanner(tmp_path / 'Celeste', on_error=failures.append).scan()

    assert [mod.metadata_name for mod in report.mods] == ['Working']
    assert report.disabled_filenames == ('broken.zip',)
    assert report.disabled_mod_names == ('_zip_broken',)
    assert len(failures) == 1
    assert failures[0].path.name == 'broken.zip'
    assert failures[0].file_path == 'everest.yaml'
    assert failures[0].stage == ModScanStage.MANIFEST
    assert failures[0].disabled
    assert isinstance(failures[0].cause, ValidationError)


def test_scanner_warns_and_crawls_an_enabled_mod_with_invalid_metadata(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'broken.zip', 'w') as archive:
        archive.writestr(
            'everest.yaml',
            '- Name: Broken\n  Version: v1.1\n  Author: Ignored by Pist\n',
        )
        archive.writestr('Maps/Broken/Map.bin', b'map data')
    with ZipFile(mods_dir / 'working.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Working\n')

    failures: list[ModScanError] = []
    report = ModScanner(tmp_path / 'Celeste', on_error=failures.append).scan()

    assert [mod.metadata_name for mod in report.mods] == ['_zip_broken', 'Working']
    assert report.mods[0].metadata_version == '0.0.0-dummy'
    assert tuple(report.mods[0].map_files) == _paths('Maps/Broken/Map.bin')
    assert len(failures) == 1
    assert failures[0].path.name == 'broken.zip'
    assert failures[0].file_path == 'everest.yaml'
    assert failures[0].stage == ModScanStage.MANIFEST
    assert not failures[0].disabled


def test_scanner_warns_and_ignores_an_undecodable_dialog(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'dialog.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Dialog\n')
        archive.writestr('Maps/Test/Map.bin', b'map data')
        archive.writestr('Dialog/English.txt', b'\xb1')

    failures: list[ModScanError] = []
    report = ModScanner(tmp_path / 'Celeste', on_error=failures.append).scan()

    assert {lang: entries.casefolded for lang, entries in report.mods[0].dialogs.items()} == {}
    assert failures[0].path.name == 'dialog.zip'
    assert failures[0].file_path == 'Dialog/English.txt'


def test_manifest_rejects_non_string_version() -> None:
    with pytest.raises(ValidationError):
        ModMetadata.model_validate({'Name': 'Example', 'Version': 1})


def test_manifest_ignores_unmatched_metadata_fields_like_everest() -> None:
    metadata = ModMetadata.model_validate(
        {'Name': 'Example', 'Version': '1.0', 'Author': 'Ignored'}
    )

    assert metadata.name == 'Example'


@pytest.mark.parametrize('value', ('1', '1.2.3.4.5', '1.a', '1.0+build', '2147483648.0'))
def test_manifest_rejects_invalid_everest_version(value: str) -> None:
    with pytest.raises(ValidationError):
        ModMetadata.model_validate({'Name': 'Example', 'Version': value})


def test_version_keeps_display_text_and_compares_numeric_prefixes() -> None:
    installed = Version.parse('1.20.0-preview')

    assert str(installed) == '1.20.0-preview'
    assert installed.is_compatible_with(Version.parse('1.2'))


def test_version_preserves_missing_system_version_components_for_dependencies() -> None:
    assert not Version.parse('1.2').is_compatible_with(Version.parse('1.2.0'))
    assert not Version.parse('1.2.0').is_compatible_with(Version.parse('1.2.0.0'))
    assert Version.parse('1.2.0.0').is_compatible_with(Version.parse('1.2.0'))
    assert Version.parse('1.3').is_compatible_with(Version.parse('1.2.999.999'))


def test_manifest_serializes_a_version_as_its_original_text() -> None:
    metadata = ModMetadata.model_validate({'Name': 'Example', 'Version': '1.20.0-preview'})

    assert metadata.model_dump(mode='json')['version'] == '1.20.0-preview'


def test_scanned_mod_requires_a_manifest_entry() -> None:
    with pytest.raises(ValidationError):
        ScannedMod(mod=LocalMod('Example.zip'), manifest=(), is_archive=True)


def test_mod_dependency_excludes_loader_entries() -> None:
    assert not is_mod_dependency('Celeste')
    assert not is_mod_dependency('Everest')
    assert not is_mod_dependency('EverestCore')
    assert is_mod_dependency('EVEREST')
    assert is_mod_dependency('FrostHelper')


def test_scanner_keeps_side_assets_and_dialog_data_separate(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'sides.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Sides\n  Version: 1.0.0\n')
        archive.writestr('Maps/Test/Map.bin', b'map data')
        archive.writestr('Maps/Test/Map-B.bin', b'map data')
        archive.writestr('Maps/Test/Map-C.bin', b'map data')
        archive.writestr('Dialog/English.txt', 'Test_Map=Map Name\n')

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]
    assert tuple(mod.map_files) == _paths(
        'Maps/Test/Map-B.bin',
        'Maps/Test/Map-C.bin',
        'Maps/Test/Map.bin',
    )
    assert mod.dialogs['en']['test_map'] == 'Map Name'


def test_scanner_preserves_content_traversal_order_without_display_sorting(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'order.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Order\n')
        for file_path in (
            'Maps/Test/10-Advanced/Map.bin',
            'Maps/Test/2-Intermediate/Map.bin',
            'Maps/Test/1-Beginner/Map-C.bin',
            'Maps/Test/1-Beginner/Map.bin',
            'Maps/Test/1-Beginner/Map-B.bin',
            'Maps/Test/1-Beginner/ZZ-HeartSide.bin',
        ):
            archive.writestr(file_path, b'map data')

    map_files = ModScanner(tmp_path / 'Celeste').scan().mods[0].map_files

    assert tuple(map_files) == _paths(
        'Maps/Test/1-Beginner/Map-B.bin',
        'Maps/Test/1-Beginner/Map-C.bin',
        'Maps/Test/1-Beginner/Map.bin',
        'Maps/Test/1-Beginner/ZZ-HeartSide.bin',
        'Maps/Test/10-Advanced/Map.bin',
        'Maps/Test/2-Intermediate/Map.bin',
    )


def test_scanner_reads_all_supported_dialog_languages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'languages.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Languages\n')
        archive.writestr('Maps/Test/Map.bin', b'map data')
        archive.writestr('Dialog/English.txt', 'Test_Map=English Map\n')
        archive.writestr('Dialog/Japanese.txt', 'Test_Map=日本語マップ\n')

    iterdir = fs.ZipPath.iterdir

    def iterdir_without_root(entry: fs.ZipPath) -> Iterator[fs.ZipPath]:
        assert entry.at.parts, 'Dialog lookup should not enumerate the ZIP root'
        return iterdir(entry)

    monkeypatch.setattr(fs.ZipPath, 'iterdir', iterdir_without_root)
    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert mod.dialogs['en']['test_map'] == 'English Map'
    assert mod.dialogs['ja']['test_map'] == '日本語マップ'


def test_scanner_matches_dialog_language_filenames_without_regard_to_case(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'languages.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Languages\n')
        archive.writestr('Maps/Test/Map.bin', b'map data')
        archive.writestr('Dialog/english.txt', 'Test_Map=Map Name\n')

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert mod.dialogs['en']['test_map'] == 'Map Name'


@pytest.mark.parametrize('dialog_path', ('dialog/English.txt', 'Dialog/English.TXT'))
def test_scanner_keeps_dialog_directory_and_extension_case_sensitive(
    tmp_path: Path, dialog_path: str
) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'languages.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Languages\n')
        archive.writestr('Maps/Test/Map.bin', b'map data')
        archive.writestr(dialog_path, 'Test_Map=Map Name\n')

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert mod.dialogs == {}


def test_scanner_uses_game_fallback_name_without_dialog(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'fallback.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Fallback\n  Version: 1.0.0\n')
        archive.writestr('Maps/Author/MicroMountain/Map.bin', b'map data')
        archive.writestr('Maps/Author/MicroMountain/Map-B.bin', b'map data')

    map_files = ModScanner(tmp_path / 'Celeste').scan().mods[0].map_files

    assert tuple(map_files) == _paths(
        'Maps/Author/MicroMountain/Map-B.bin',
        'Maps/Author/MicroMountain/Map.bin',
    )


def test_scanner_groups_collab_maps_under_their_lobbies(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'collab.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: TestCollab\n')
        archive.writestr('CollabUtils2CollabID.txt', 'TestCollab\n')
        archive.writestr('Maps/TestCollab/0-Lobbies/0-Prologue.bin', b'map data')
        archive.writestr('Maps/TestCollab/0-Lobbies/1-Beginner.bin', b'map data')
        archive.writestr('Maps/TestCollab/0-Gyms/1-Beginner.bin', b'map data')
        archive.writestr('Maps/TestCollab/1-Beginner/Map.bin', b'map data')
        archive.writestr(
            'Dialog/English.txt',
            'TestCollab_0_Lobbies=Test Collab\n'
            'TestCollab_0_Lobbies_0_Prologue=Prologue\n'
            'TestCollab_0_Lobbies_1_Beginner=Beginner Lobby\n'
            'TestCollab_1_Beginner_Map=Playable Map\n',
        )

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert tuple(mod.map_files) == _paths(
        'Maps/TestCollab/0-Gyms/1-Beginner.bin',
        'Maps/TestCollab/0-Lobbies/0-Prologue.bin',
        'Maps/TestCollab/0-Lobbies/1-Beginner.bin',
        'Maps/TestCollab/1-Beginner/Map.bin',
    )


def test_scanner_retains_collab_lobby_levelset_dialog_entries(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'collab.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: TestCollab\n')
        archive.writestr('CollabUtils2CollabID.txt', 'TestCollab\n')
        archive.writestr('Maps/TestCollab/0-Lobbies/1-Maps.bin', b'map data')
        archive.writestr(
            'Dialog/English.txt',
            'modname_TestCollab=Updater Name\n'
            'levelset_TestCollab_0_Lobbies=LevelSet Name\n'
            'TestCollab_0_Lobbies=Fallback Name\n',
        )

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert mod.dialogs['en'].casefolded == {
        'modname_testcollab': 'Updater Name',
        'levelset_testcollab_0_lobbies': 'LevelSet Name',
        'testcollab_0_lobbies': 'Fallback Name',
    }


def test_scanner_groups_multiple_collab_levelsets_without_reading_lobby_bins(
    tmp_path: Path,
) -> None:
    mods_dir = tmp_path / 'Celeste' / 'Mods'
    mods_dir.mkdir(parents=True)
    with ZipFile(mods_dir / 'collab.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: TestCollab\n')
        archive.writestr('CollabUtils2CollabID.txt', 'TestCollab\n')
        archive.writestr('Maps/TestCollab/0-Lobbies/1-Maps.bin', b'not parsed')
        archive.writestr('Maps/TestCollab/1-Maps/Map.bin', b'not parsed')
        archive.writestr('Maps/TestCollab/1-Submissions/Submission.bin', b'not parsed')

    mod = ModScanner(tmp_path / 'Celeste').scan().mods[0]

    assert tuple(mod.map_files) == _paths(
        'Maps/TestCollab/0-Lobbies/1-Maps.bin',
        'Maps/TestCollab/1-Maps/Map.bin',
        'Maps/TestCollab/1-Submissions/Submission.bin',
    )


@pytest.mark.parametrize('failed', ['', 'Maps', 'Maps/Blocked'])
def test_map_enumeration_errors_have_a_location_and_allow_continuation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed: str
) -> None:
    package = tmp_path / 'Example'
    (package / 'Maps/Blocked').mkdir(parents=True)
    (package / 'Maps/Visible').mkdir()
    (package / 'Maps/Visible/A.bin').touch()
    (package / 'everest.yaml').write_text('- Name: Example\n', encoding='utf-8')
    denied = package / failed
    scandir = os.scandir

    def scan(path: str | Path) -> AbstractContextManager[Iterator[os.DirEntry[str]]]:
        if Path(path) == denied:
            raise PermissionError(13, 'denied', str(path))
        return scandir(path)

    monkeypatch.setattr(os, 'scandir', scan)
    errors: list[ModScanError] = []
    scanner = ModScanner(tmp_path, on_error=errors.append)
    mod = scanner.read_mod(package, disabled=True, read_dialogs=False)
    assert mod is not None
    assert mod.map_files == (_paths('Maps/Visible/A.bin') if failed == 'Maps/Blocked' else ())
    assert len(errors) == 1
    error = errors[0]
    assert error.path == package and error.file_path == (failed or 'Maps')
    assert error.stage == ModScanStage.MAPS and error.disabled
    assert isinstance(error.cause, PermissionError)
    with pytest.raises(ModScanError):
        ModScanner(tmp_path).read_mod(package, read_dialogs=False)

    def abort(error: ModScanError) -> None:
        raise PermissionError('callback stopped scan')

    with pytest.raises(PermissionError, match='callback stopped scan'):
        ModScanner(tmp_path, on_error=abort).read_mod(package, read_dialogs=False)


@pytest.mark.parametrize('archive', [False, True])
@pytest.mark.parametrize(
    ('raw', 'expected', 'issue'),
    [
        (None, None, None),
        ('  Pack\r\n', 'Pack', None),
        ('', None, 'empty'),
        (' \r\n\t', None, 'empty'),
        (' One\r\nTwo\n', 'One\nTwo', 'multiline'),
        ('One\rTwo\n\nThree', 'One\nTwo\n\nThree', 'multiline'),
    ],
)
def test_collab_id_notices_preserve_the_complete_trimmed_id(
    tmp_path: Path,
    archive: bool,
    raw: str | None,
    expected: str | None,
    issue: str | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    package = tmp_path / ('example.zip' if archive else 'example')
    files = {'everest.yaml': '- Name: Example\n'}
    if raw is not None:
        files['CollabUtils2CollabID.txt'] = raw
    if archive:
        with ZipFile(package, 'w') as output:
            for name, text in files.items():
                output.writestr(name, text.encode('utf-8-sig'))
    else:
        package.mkdir()
        for name, text in files.items():
            (package / name).write_bytes(text.encode('utf-8-sig'))

    assert LocalMod(package).read_collab_id() == expected
    mod = ModScanner(tmp_path).read_mod(package)
    assert mod is not None and mod.collab_id == expected
    if issue is None:
        assert not caplog.records
    else:
        assert len(caplog.records) == 2
        for record in caplog.records:
            assert record.levelno == logging.WARNING
            assert package.name in record.message
            assert 'CollabUtils2CollabID.txt' in record.message
            assert issue in record.message

    caplog.clear()
    notices: list[tuple[Path, str, bool]] = []
    scanner = ModScanner(
        tmp_path,
        on_collab_id_notice=lambda path, reason, disabled: notices.append((path, reason, disabled)),
    )
    scanned = scanner.read_mod(package, disabled=True)
    assert scanned is not None and scanned.collab_id == expected
    assert notices == ([] if issue is None else [(package, issue, True)])
    assert not caplog.records


def test_collab_id_notice_failure_propagates_outside_read_error_handling(tmp_path: Path) -> None:
    package = tmp_path / 'Example.zip'
    with ZipFile(package, 'w') as output:
        output.writestr('everest.yaml', '- Name: Example')
        output.writestr('CollabUtils2CollabID.txt', b'')

    def abort(path: Path, issue: str, disabled: bool) -> None:
        raise PermissionError('notice rejected')

    errors: list[ModScanError] = []
    scanner = ModScanner(tmp_path, on_error=errors.append, on_collab_id_notice=abort)
    with pytest.raises(PermissionError, match='notice rejected'):
        scanner.read_mod(package)
    assert errors == []
    package.unlink()


@pytest.mark.parametrize(
    'manifest', [None, '', '- Name: [', '- Name: Valid\n- Name: Invalid\n  Version: 1\n']
)
def test_full_and_manifest_only_scans_share_fallback_for_the_whole_package(
    tmp_path: Path, manifest: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    with ZipFile(mods / 'Bundle.v1.zip', 'w') as archive:
        if manifest is not None:
            archive.writestr('everest.yaml', manifest)
        archive.writestr('Maps/Example/Map.bin', b'map data')
    (full,) = ModScanner(tmp_path).scan().mods
    assert len(caplog.records) == int(bool(manifest))
    assert full.metadata_names == ('_zip_Bundle.v1',)
    assert full.metadata_version == '0.0.0-dummy'
    assert full.map_files == (ContentPath('Maps/Example/Map.bin'),)
    errors: list[ModScanError] = []
    (inventory,) = ModScanner(tmp_path, on_error=errors.append).scan_manifests().mods
    assert inventory.manifest == full.manifest
    assert not hasattr(inventory, 'map_files')
    assert [error.stage for error in errors] == ([ModScanStage.MANIFEST] if manifest else [])


@pytest.mark.parametrize('archive', [True, False])
def test_empty_sequence_keeps_package_without_registration_or_content(
    tmp_path: Path, archive: bool
) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    path = mods / ('Empty.zip' if archive else 'Empty')
    if archive:
        with ZipFile(path, 'w') as package:
            package.writestr('everest.yaml', '[]')
            package.writestr('Dialog/English.txt', b'\xff')
    else:
        path.mkdir()
        (path / 'everest.yaml').write_text('[]', encoding='utf-8')
        (path / 'CollabUtils2CollabID.txt').write_bytes(b'\xff')
    errors: list[ModScanError] = []
    scanner = ModScanner(tmp_path, on_error=errors.append)
    assert LocalMod(path).read_manifest() == ()
    inventory = scanner.scan_manifests()
    (installed,) = inventory.mods
    assert (
        installed.primary_metadata is installed.metadata_name is installed.metadata_version is None
    )
    assert not scanner.scan().mods and not errors
    manager = ModManager.from_inventory(inventory)
    plan = manager.resolve(f'file:{path.name}')
    assert not plan.issues and not plan.resolution_issues
    assert plan.selection.enabled == (path.name,)
    assert not plan.check.loading.mods and not plan.check.loading.providers
    assert manager.disable(path.name).changes.to_disable == (path.name,)


@pytest.mark.parametrize('archive', [True, False])
@pytest.mark.parametrize('text', ['- Name: [', '- Name: Broken\n  Version: 1\n'])
def test_manifest_context_belongs_to_the_reader(tmp_path: Path, archive: bool, text: str) -> None:
    with pytest.raises(ValueError) as raw:
        parse_manifest(text)
    assert not getattr(raw.value, '__notes__', ())
    if archive:
        package = tmp_path / 'Broken.zip'
        with ZipFile(package, 'w') as output:
            output.writestr('everest.yml', text)
        location = f'{package}!/everest.yml'
    else:
        package = tmp_path / 'Broken'
        package.mkdir()
        manifest = package / 'everest.yml'
        manifest.write_text(text, encoding='utf-8')
        location = str(manifest)
    with pytest.raises(type(raw.value)) as caught:
        LocalMod(package).read_manifest()
    assert str(caught.value) == str(raw.value)
    assert caught.value.__notes__ == [f'While reading {location}.']

    errors: list[ModScanError] = []
    ModScanner(tmp_path, on_error=errors.append).read_installed_mod(package)
    (error,) = errors
    assert error.path == package and error.file_path == 'everest.yml'
    assert str(error).count(str(package)) == 1 and 'everest.yaml' not in str(error)


def test_manifest_matches_only_exact_yaml_keys_including_nested_declarations() -> None:
    (entry,) = parse_manifest(
        '- Name: Test\n  version: 2.1\n  optional_dependencies: [{Name: Absent}]\n'
        '  Dependencies: [{Name: A, version: 2.1}]\n'
    )
    assert entry.version is None and not entry.optional_dependencies
    assert entry.dependencies[0].name == 'A' and entry.dependencies[0].version is None
    assert ModMetadata(name='Internal', version=Version.parse('2.1')).name == 'Internal'


@pytest.mark.parametrize('raw', ['1.0 ', ' +1. +0 ', '1 .\t0-beta', '0001.0000'])
def test_system_version_accepts_ascii_integer_whitespace_and_signs(raw: str) -> None:
    assert Version.parse(raw).numbers == (1, 0, -1, -1)
    assert str(Version.parse(raw)) == raw


@pytest.mark.parametrize('raw', ['１.０', '1.0\u00a0', '1.+ 2', '1.0_0', '1.٢'])
def test_system_version_rejects_non_ascii_or_non_decimal_components(raw: str) -> None:
    with pytest.raises(ValueError):
        Version.parse(raw)
