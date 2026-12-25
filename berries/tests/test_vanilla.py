lazy from pathlib import Path

import pytest

from berries.game import dialog, vanilla
from berries.game.content import CONTENT_DIRNAME


def test_vanilla_dialogs_ignore_unknown_files_and_report_decoding_errors(tmp_path: Path) -> None:
    assert vanilla.load_dialogs(tmp_path) == {}
    directory = tmp_path / 'Content' / 'Dialog'
    directory.mkdir(parents=True)
    (directory / 'Unknown.txt').write_text('TITLE=Ignored\n', encoding='utf-8')
    (directory / 'English.txt').write_bytes(bytes((255,)))
    with pytest.raises(dialog.DialogReadError):
        vanilla.load_dialogs(tmp_path)
    failures: list[dialog.DialogReadError] = []
    assert vanilla.load_dialogs(tmp_path, on_error=failures.append) == {}
    assert len(failures) == 1


def test_vanilla_discovers_visible_maps_with_exact_names(tmp_path: Path) -> None:
    content = tmp_path / CONTENT_DIRNAME
    maps = content / 'maps'
    maps.mkdir(parents=True)
    (maps / 'A.bin').write_bytes(b'')
    assert vanilla.load_maps(tmp_path) == []

    maps.rename(content / 'Other')
    maps = content / 'Maps'
    maps.mkdir()
    (maps / 'A.bin').write_bytes(b'')
    (maps / 'B.BIN').write_bytes(b'')
    (maps / '.hidden.bin').write_bytes(b'')
    (maps / 'Directory.bin').mkdir()
    (maps / 'Directory.bin' / 'C.bin').write_bytes(b'')
    (maps / '.hidden').mkdir()
    (maps / '.hidden' / 'D.bin').write_bytes(b'')

    assert [map_file.file_path.as_posix() for map_file in vanilla.load_maps(tmp_path)] == [
        'Maps/A.bin',
        'Maps/Directory.bin/C.bin',
    ]


def test_vanilla_dialogs_check_actual_directory_and_language_spelling(tmp_path: Path) -> None:
    root = tmp_path / CONTENT_DIRNAME
    wrong = root / 'dialog'
    wrong.mkdir(parents=True)
    (wrong / 'English.txt').write_text('KEY=Unexpected', encoding='utf-8')
    assert vanilla.load_dialogs(tmp_path) == {}

    wrong.rename(root / 'Other')
    directory = root / 'Dialog'
    directory.mkdir()
    (directory / 'english.txt').write_text('KEY=Expected', encoding='utf-8')
    (directory / 'French.TXT').write_text('KEY=Unexpected', encoding='utf-8')
    result = vanilla.load_dialogs(tmp_path)
    assert set(result) == {'en'}
    assert result['en']['KEY'] == 'Expected'


def test_vanilla_dialog_discovery_reports_errors_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / CONTENT_DIRNAME
    root.mkdir()
    failure = PermissionError('Cannot enumerate Content')

    def deny(path: Path) -> None:
        assert path == root
        raise failure

    monkeypatch.setattr('os.scandir', deny)
    with pytest.raises(dialog.DialogReadError) as raised:
        vanilla.load_dialogs(tmp_path)
    assert raised.value.path == root / 'Dialog'
    assert raised.value.cause is raised.value.__cause__ is failure
    errors: list[dialog.DialogReadError] = []
    assert vanilla.load_dialogs(tmp_path, on_error=errors.append) == {}
    assert len(errors) == 1 and errors[0].cause is failure

    def abort(error: dialog.DialogReadError) -> None:
        raise OSError('stop reading')

    with pytest.raises(OSError, match='stop reading'):
        vanilla.load_dialogs(tmp_path, on_error=abort)
