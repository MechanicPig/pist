import pytest

from berries.game import dialog
from berries.game.content import ContentPath
from berries.game.dialog import key_from_campaign_dir, key_from_map_file


@pytest.mark.parametrize(
    ('filename', 'language'),
    [('English.txt', 'en'), ('english.txt', 'en'), ('English.TXT', None), ('Unknown.txt', None)],
)
def test_language_from_filename_matches_known_names(filename: str, language: str | None) -> None:
    assert dialog.language_from_filename(filename) == language


def test_key_from_map_file_uses_everest_path_spelling() -> None:
    assert key_from_map_file(ContentPath('Maps/Author/Pack/Map.bin')) == 'Author_Pack_Map'
    assert (
        key_from_map_file(ContentPath('Maps/Author/Pack Name/Map-Name.bin'))
        == 'Author_Pack_Name_Map_Name'
    )
    assert (
        key_from_map_file(ContentPath('Maps/Author/Pack.Name/Map+Name.bin'))
        == 'Author_Pack.Name_Map_Name'
    )


def test_key_from_campaign_dir_supports_root_and_nested_paths() -> None:
    assert key_from_campaign_dir(ContentPath('Maps')) == ''
    assert key_from_campaign_dir(ContentPath('Maps/Author/Pack Name')) == 'Author_Pack_Name'
    assert key_from_campaign_dir(ContentPath('Maps/Author/Pack.Name')) == 'Author_Pack.Name'


def test_to_key_uses_everests_conversion() -> None:
    assert dialog.to_key('Author/Pack-Name+Map Name') == 'Author_Pack_Name_Map_Name'
    assert dialog.to_key('Author/Pack.Name\\地图') == 'Author_Pack.Name\\地图'
    assert dialog.to_key('') == ''


@pytest.mark.parametrize(
    'map_file',
    ('maps/Author/Pack/Map.bin', 'Maps/Author/Pack/Map.BIN'),
)
def test_key_from_map_file_requires_exact_virtual_path_spelling(map_file: str) -> None:
    with pytest.raises(ValueError, match='Not a map file path'):
        key_from_map_file(ContentPath(map_file))
