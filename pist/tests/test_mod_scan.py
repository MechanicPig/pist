"""Application-only ordering and recovery policies for Mod scanning."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from berries.game.content import ContentPath
from berries.game.mods import scanner as backend
from berries.game.mods.manifest import parse_manifest
from berries.game.mods.scanner import ModScanStage
from pist.mod_scan import ModScanDiagnostic, ModScanner, map_sort_key
lazy from berries.game.mods.scanner import ModScanProgress


def test_display_sort_groups_sides_and_keeps_heart_side_last() -> None:
    paths = [
        ContentPath(path)
        for path in (
            'Maps/Test/10-Advanced/Map.bin',
            'Maps/Test/2-Intermediate/Map.bin',
            'Maps/Test/1-Beginner/Map-C.bin',
            'Maps/Test/1-Beginner/Map.bin',
            'Maps/Test/1-Beginner/Map-B.bin',
            'Maps/Test/1-Beginner/ZZ-HeartSide.bin',
        )
    ]
    assert sorted(paths, key=map_sort_key) == [paths[i] for i in (3, 4, 2, 1, 0, 5)]


def test_display_sort_groups_mixed_everest_markers_by_number_and_name() -> None:
    stems = ['1A-Alpha', '1H-Alpha', '1-Alpha-C', '1-Beta', '1B-Beta', 'ZZ-HeartSide-X']
    maps = [ContentPath(f'Maps/Pack/{stem}.bin') for stem in stems]
    shuffled = [maps[i] for i in (5, 3, 1, 4, 2, 0)]
    assert sorted(shuffled, key=map_sort_key) == maps


def test_display_sort_leaves_the_game_scan_snapshot_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    with ZipFile(mods_dir / 'Example.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: 1.0.0\n')
        archive.writestr('Maps/Example/Map-B.bin', b'')
        archive.writestr('Maps/Example/Map.bin', b'')
    original = backend.ModScanner(tmp_path).scan()
    monkeypatch.setattr(backend.ModScanner, 'scan', lambda *args, **kwargs: original)

    report = ModScanner(tmp_path).scan()

    assert tuple(path.name for path in original.mods[0].map_files) == ('Map-B.bin', 'Map.bin')
    assert tuple(path.name for path in report.mods[0].map_files) == ('Map.bin', 'Map-B.bin')
    assert report.mods[0] is not original.mods[0]
    assert report.mods[0].dialogs is original.mods[0].dialogs


def test_path_notices_skip_noncanonical_maps_and_preserve_severity(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    with ZipFile(mods_dir / 'Example.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: 1.0.0\n')
        archive.writestr('Maps/Pack/A.bin', b'map')
        archive.writestr('Maps/Pack//A.bin', b'placeholder')
        archive.writestr('Maps/./B.bin', b'ignored')
        archive.writestr('Maps/../C.bin', b'ignored')
    scanner = ModScanner(tmp_path)
    report = scanner.scan()
    assert report.mods[0].map_files == (ContentPath('Maps/Pack/A.bin'),)
    assert len(report.warnings) == 1
    assert report.warnings[0].severity == 'warning'
    assert '连续斜杠' in report.warnings[0].message
    assert len(report.infos) == 2
    assert all(message.severity == 'info' for message in report.infos)
    assert sum(line.startswith('[info]') for line in report.diagnostics) == 2
    assert report.model_dump(mode='json')['infos'][0]['severity'] == 'info'
    assert len(scanner.scan().infos) == 2


def test_scan_diagnostics_keep_notes_when_shortening_validation_errors() -> None:
    with pytest.raises(ValidationError) as caught:
        parse_manifest('- Name: Example\n  Version: invalid\n')
    caught.value.add_note('Check the dependency list.')
    error = backend.ModScanError(
        Path('Example.zip'), 'everest.yml', ModScanStage.MANIFEST, caught.value
    )
    assert str(error).count('Check the dependency list.') == 1
    error.add_note('Using dummy metadata.')
    message = ModScanDiagnostic.from_error(error).message
    assert 'Version' in message and 'input_value' not in message
    assert message.count('Check the dependency list.') == 1
    assert message.count('Using dummy metadata.') == 1


def test_scan_export_distinguishes_disabled_mods_from_their_modules(tmp_path: Path) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    with ZipFile(mods / 'Tools.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Helper\n- Name: Extra\n')
    (mods / 'blacklist.txt').write_bytes(b'Tools.zip\n')
    (mods / 'Broken.zip').write_bytes(b'invalid')
    exported = json.loads(ModScanner(tmp_path).scan().model_dump_json())
    assert exported['disabled_filenames'] == ['Tools.zip']
    assert exported['disabled_module_names'] == ['Extra', 'Helper']
    assert exported['warnings'][0]['stage'] == 'open'


def test_application_scan_recovers_formats_diagnostics_and_sorts(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    with ZipFile(mods_dir / 'Example.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: invalid\n')
        archive.writestr('Maps/Example/Map-B.bin', b'')
        archive.writestr('Maps/Example/Map.bin', b'')
        archive.writestr('Dialog/English.txt', b'\xff')
        archive.writestr('Dialog/Japanese.txt', 'TITLE=Kept')
    progress: list[ModScanProgress] = []
    report = ModScanner(tmp_path).scan(on_progress=progress.append)
    assert report.mods[0].primary.name == '_zip_Example'
    assert [path.name for path in report.mods[0].map_files] == ['Map.bin', 'Map-B.bin']
    assert {lang: entries.casefolded for lang, entries in report.mods[0].dialogs.items()} == {
        'ja': {'title': 'Kept'}
    }
    assert {warning.stage for warning in report.warnings} == {
        ModScanStage.MANIFEST,
        ModScanStage.DIALOG,
    }
    assert report.warnings[0].message.startswith('Mod 元数据无效：')
    assert 'Value error' not in report.warnings[0].message
    assert report.warnings[1].message.startswith('Dialog 读取失败：')
    assert progress[-1].completed == progress[-1].total == 1
    exported = json.loads(report.model_dump_json())
    assert exported['warnings'] == [warning.model_dump(mode='json') for warning in report.warnings]
    assert exported['mods'] == [mod.model_dump(mode='json') for mod in report.mods]
    assert 'source' not in exported['mods'][0]
    catalog = report.load_catalog(tmp_path)
    assert catalog.diagnostics == report.diagnostics
    assert catalog.catalog.campaigns[0].ref == 'Example'


def test_application_scan_keeps_report_diagnostics_independent_between_runs(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    source = mods_dir / 'Example.zip'
    source.write_bytes(b'Not a ZIP')
    scanner = ModScanner(tmp_path)
    first = scanner.scan()
    assert len(first.warnings) == 1
    with ZipFile(source, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Fixed\n')
    second = scanner.scan()
    assert second.warnings == ()
    assert len(first.warnings) == 1


def test_application_catalog_composes_scan_and_content_loading_diagnostics(tmp_path: Path) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    with ZipFile(mods_dir / 'Example.zip', 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n  Version: invalid\n')
    directory = tmp_path / 'Content' / 'Dialog'
    directory.mkdir(parents=True)
    (directory / 'English.txt').write_bytes(b'\xff')
    report = ModScanner(tmp_path).scan()
    catalog = report.load_catalog(tmp_path)
    assert len(catalog.diagnostics) == 2
    assert catalog.diagnostics[0] == report.diagnostics[0]
    assert 'English.txt' in catalog.diagnostics[1]


@pytest.mark.parametrize(
    ('data', 'expected', 'detail'),
    [(b' \r\n', None, '为空'), (b'One\r\nTwo', 'One\nTwo', '多行')],
)
def test_collab_id_warning_reaches_inventory_and_catalog(
    tmp_path: Path, data: bytes, expected: str | None, detail: str
) -> None:
    mods_dir = tmp_path / 'Mods'
    mods_dir.mkdir()
    with ZipFile(mods_dir / 'Example.zip', 'w') as output:
        output.writestr('everest.yaml', '- Name: Example')
        output.writestr('CollabUtils2CollabID.txt', data)
        output.writestr('Maps/Example/Map.bin', b'')
    report = ModScanner(tmp_path).scan()
    assert report.mods[0].collab_id == expected
    assert report.mods[0].map_files == (ContentPath('Maps/Example/Map.bin'),)
    (warning,) = report.warnings
    assert warning.stage == ModScanStage.COLLAB_ID
    assert warning.severity == 'warning' and not warning.disabled
    assert detail in warning.message
    assert json.loads(report.model_dump_json())['warnings'][0]['stage'] == 'collab_id'
    (message,) = report.load_catalog(tmp_path).diagnostics
    assert 'Example.zip/CollabUtils2CollabID.txt' in message
    assert warning.message in message


def test_undecodable_collab_id_only_reports_the_read_failure(tmp_path: Path) -> None:
    mod_path = tmp_path / 'Mods' / 'Example'
    mod_path.mkdir(parents=True)
    (mod_path / 'everest.yaml').write_text('- Name: Example', encoding='utf-8')
    (mod_path / 'CollabUtils2CollabID.txt').write_bytes(b'\xff')
    report = ModScanner(tmp_path).scan()
    assert report.mods[0].collab_id is None
    (warning,) = report.warnings
    assert warning.stage == ModScanStage.TEXT
    assert warning.file_path == 'CollabUtils2CollabID.txt'
