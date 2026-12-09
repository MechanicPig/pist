from pathlib import Path

import pytest

from berries.game import dialog, vanilla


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
