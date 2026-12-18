import pytest

from berries.game.content import ContentPath
from berries.game.dialog_keys import campaign_dir_key, map_file_key, posix_key


def test_map_file_key_uses_everest_path_spelling() -> None:
    assert map_file_key(ContentPath('Maps/Author/Pack/Map.bin')) == 'Author_Pack_Map'
    assert (
        map_file_key(ContentPath('Maps/Author/Pack Name/Map-Name.bin'))
        == 'Author_Pack_Name_Map_Name'
    )
    assert (
        map_file_key(ContentPath('Maps/Author/Pack.Name/Map+Name.bin'))
        == 'Author_Pack.Name_Map_Name'
    )


def test_campaign_dir_key_supports_root_and_nested_paths() -> None:
    assert campaign_dir_key(ContentPath('Maps')) == ''
    assert campaign_dir_key(ContentPath('Maps/Author/Pack Name')) == 'Author_Pack_Name'
    assert campaign_dir_key(ContentPath('Maps/Author/Pack.Name')) == 'Author_Pack.Name'


def test_posix_key_uses_everests_conversion() -> None:
    assert posix_key('Author/Pack-Name+Map Name') == 'Author_Pack_Name_Map_Name'
    assert posix_key('Author/Pack.Name\\地图') == 'Author_Pack.Name\\地图'
    assert posix_key('') == ''


@pytest.mark.parametrize(
    'map_file',
    ('maps/Author/Pack/Map.bin', 'Maps/Author/Pack/Map.BIN'),
)
def test_map_file_key_requires_exact_virtual_path_spelling(map_file: str) -> None:
    with pytest.raises(ValueError, match='Not a map file path'):
        map_file_key(ContentPath(map_file))
