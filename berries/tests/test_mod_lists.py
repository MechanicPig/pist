"""Read and edit user-maintained Everest blacklists and whitelists."""

from codecs import BOM_UTF8
lazy from pathlib import Path

import pytest

from berries.game.mods.lists import read_list, render_list, update_list


def test_read_list_distinguishes_missing_and_empty_lists(tmp_path: Path) -> None:
    path = tmp_path / 'whitelist.txt'
    assert read_list(path) is None
    path.write_bytes(b'')
    assert read_list(path) == set()
    path.write_bytes(BOM_UTF8 + b'# Comment\r\n \t\n\n')
    assert read_list(path) == set()


def test_read_list_keeps_only_filenames_and_checks_comments_before_trimming(tmp_path: Path) -> None:
    path = tmp_path / 'blacklist.txt'
    path.write_bytes(b'#Ignored.zip\n\n Pack.zip \nPack.zip\n #Literal.zip\n')
    assert read_list(path) == {'Pack.zip', '#Literal.zip'}


def test_render_list_terminates_each_entry_without_adding_blank_lines() -> None:
    assert render_list([]) == ''
    assert render_list(['A.zip']) == 'A.zip\n'
    assert render_list(iter(['A.zip', 'B']), '\r\n') == 'A.zip\r\nB\r\n'


def test_empty_filename_does_not_match_blank_lines_or_comments() -> None:
    orig = b'# Keep\n\n \t\n'
    assert update_list(orig, remove='') == orig
    with pytest.raises(ValueError, match='Cannot represent'):
        update_list(orig, add='')


@pytest.mark.parametrize('bom', [b'', BOM_UTF8])
@pytest.mark.parametrize('newline', ['\n', '\r\n', '\r'])
def test_update_list_preserves_untouched_lines_and_appends_once(bom: bytes, newline: str) -> None:
    orig = (
        bom
        + newline.join(
            ['# 地图', 'Pack.zip', '', ' Pack.zip ', 'pack.zip', ' Other.zip ', 'stale.zip']
        ).encode()
    )
    add = ('Other.zip', 'New.zip', 'New.zip')
    updated = update_list(orig, add=iter(add), remove='Pack.zip')
    assert (
        updated
        == bom
        + newline.join(
            ['# 地图', '', 'pack.zip', ' Other.zip ', 'stale.zip', 'New.zip', '']
        ).encode()
    )
    assert update_list(updated, add=add, remove='Pack.zip') == updated


def test_update_list_keeps_mixed_line_endings_and_missing_final_newline() -> None:
    orig = b'# Keep\nRoot.zip\r\nOther.zip\r\nLast.zip'
    updated = update_list(orig, add='Other.zip', remove=['Root.zip'])
    assert updated == b'# Keep\nOther.zip\r\nLast.zip'


def test_update_list_removes_before_adding_in_request_order() -> None:
    orig = b'A.zip\nB.zip\nA.zip\n'
    updated = update_list(orig, add=['Z.zip', 'A.zip'], remove=iter(['A.zip', 'B.zip']))
    assert updated == b'Z.zip\nA.zip\n'


def test_update_list_keeps_unicode_seps_inside_filenames() -> None:
    orig = 'Pack\u2028Other.zip\nOther.zip\n'.encode()
    assert update_list(orig, remove='Other.zip') == 'Pack\u2028Other.zip\n'.encode()


def test_update_list_rejects_invalid_utf8() -> None:
    with pytest.raises(UnicodeDecodeError):
        update_list(b'\xff', add='New.zip')
