"""Apply physical package switches to user-maintained Everest blacklists."""

from codecs import BOM_UTF8

import pytest

from berries.game.mods import ModChanges
from berries.game.mods.lists import apply_blacklist_changes


@pytest.mark.parametrize('bom', [b'', BOM_UTF8])
@pytest.mark.parametrize('newline', ['\n', '\r\n', '\r'])
def test_blacklist_changes_preserve_untouched_lines_and_append_once(
    bom: bytes, newline: str
) -> None:
    original = (
        bom
        + newline.join(
            ['# 地图', 'Pack.zip', '', ' Pack.zip ', 'pack.zip', ' Other.zip ', 'stale.zip']
        ).encode()
    )
    changes = ModChanges(('Pack.zip',), ('Other.zip', 'New.zip'))
    updated = apply_blacklist_changes(original, changes)
    assert (
        updated
        == bom
        + newline.join(
            ['# 地图', '', 'pack.zip', ' Other.zip ', 'stale.zip', 'New.zip', '']
        ).encode()
    )
    assert apply_blacklist_changes(updated, changes) == updated


def test_blacklist_changes_keep_mixed_line_endings_and_missing_final_newline() -> None:
    original = b'# Keep\nRoot.zip\r\nOther.zip\r\nLast.zip'
    changes = ModChanges(('Root.zip',), ('Other.zip',))
    assert apply_blacklist_changes(original, changes) == b'# Keep\nOther.zip\r\nLast.zip'


def test_blacklist_changes_reject_invalid_utf8() -> None:
    with pytest.raises(UnicodeDecodeError):
        apply_blacklist_changes(b'\xff', ModChanges((), ('New.zip',)))
