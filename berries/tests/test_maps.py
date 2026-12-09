import pytest

from berries.game.content import ContentPath
from berries.game.maps import campaign_dir_for_map_file, split_map_side_suffix


@pytest.mark.parametrize(
    ('filename', 'base', 'side'),
    [('Map-B.bin', 'Map.bin', 'B'), ('Map.bin', 'Map.bin', None), ('Map-b.bin', 'Map-b.bin', None)],
)
def test_split_map_side_suffix_is_case_sensitive(
    filename: str, base: str, side: str | None
) -> None:
    directory = ContentPath('Maps/Author/Pack')
    assert split_map_side_suffix(directory / filename) == (directory / base, side)


def test_campaign_dir_for_map_file_requires_a_maps_path() -> None:
    assert campaign_dir_for_map_file(ContentPath('Maps/Author/Pack/Map.bin')) == ContentPath(
        'Maps/Author/Pack'
    )
    with pytest.raises(ValueError, match='Not a map file path'):
        campaign_dir_for_map_file(ContentPath('Content/Maps/Author/Pack/Map.bin'))
