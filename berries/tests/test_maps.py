import pytest

from berries.game.content import ContentPath
from berries.game.maps import campaign_dir_for_map_file


def test_campaign_dir_for_map_file_requires_a_maps_path() -> None:
    assert campaign_dir_for_map_file(ContentPath('Maps/Author/Pack/Map.bin')) == ContentPath(
        'Maps/Author/Pack'
    )
    with pytest.raises(ValueError, match='Not a map file path'):
        campaign_dir_for_map_file(ContentPath('Content/Maps/Author/Pack/Map.bin'))
