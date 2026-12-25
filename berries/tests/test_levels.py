import operator as op
from pathlib import Path

import pytest
from collex import CaseFoldDict

from berries.game import collab
from berries.game.content import ContentPath
from berries.game.levels import (
    Level,
    LevelSide,
    assemble_mod_levels,
    assemble_vanilla_levels,
    local_sid_for_map_file,
    parse_mod_name,
)
from berries.game.localizer import Localizer
from berries.game.map_data import MapData, MapElement
from berries.game.maps import ModMap, VanillaMap
from berries.game.mods import LocalMod
lazy from berries.game.maps import Map


def _mod_map(path: str) -> Map:
    mod = LocalMod('Example.zip')
    return ModMap(ContentPath(path), mod)


def _vanilla_map(path: str) -> Map:
    return VanillaMap(ContentPath(path), Path('Content'))


@pytest.mark.parametrize(
    ('side', 'i', 'name'),
    ((LevelSide.A, 0, 'A'), (LevelSide.B, 1, 'B'), (LevelSide.C, 2, 'C')),
)
def test_side_is_a_sequence_index_with_an_explicit_text_name(
    side: LevelSide, i: int, name: str
) -> None:
    assert op.index(side) == i
    assert LevelSide(i) is side and LevelSide[name] is side
    assert ('a', 'b', 'c')[side] == name.lower()
    assert not isinstance(side, str)


def test_map_markers_are_distinct_from_side_names() -> None:
    for side in LevelSide:
        assert LevelSide.get(side.name) is side
    for marker, expected in (('H', LevelSide.B), ('X', LevelSide.C)):
        assert LevelSide.get(marker) is expected
        with pytest.raises(KeyError):
            _ = LevelSide[marker]
    assert tuple(LevelSide.__members__) == ('A', 'B', 'C')
    for marker in ('', 'b', 'BSide', '1'):
        assert LevelSide.get(marker) is None


@pytest.mark.parametrize(
    ('stem', 'order', 'name', 'side'),
    [
        ('Map-B', None, 'Map', LevelSide.B),
        ('Map', None, 'Map', LevelSide.A),
        ('Map-b', None, 'Map-b', LevelSide.A),
        ('01B-Map-X', 1, 'Map', LevelSide.B),
        ('1-Map-X', 1, 'Map', LevelSide.C),
        ('1-H', None, '1', LevelSide.B),
        ('2147483648C-Map', None, 'Map', LevelSide.C),
    ],
)
def test_parse_mod_name_reads_side_candidates(
    stem: str, order: int | None, name: str, side: LevelSide
) -> None:
    parsed = parse_mod_name(stem)
    assert (parsed.order, parsed.name, parsed.local_side) == (order, name, side)


def test_local_base_stems_keep_order_spelling_and_reject_false_a_sides() -> None:
    assert set(parse_mod_name('01H-Map').local_base_stems()) == {'01-Map', '01A-Map', '01-Map-A'}
    assert set(parse_mod_name('1C-B').local_base_stems()) == {'1A-B', '1-B-A'}
    assert set(parse_mod_name('1-X').local_base_stems()) == {'1', '1-A'}


@pytest.mark.parametrize(
    ('path', 'vanilla_key', 'mod_key'),
    [
        ('Maps/1-ForsakenCity.bin', 'AREA_1', '1_ForsakenCity'),
        ('Maps/1H-ForsakenCity.bin', 'AREA_1', '1H_ForsakenCity'),
        ('Maps/1X-ForsakenCity.bin', 'AREA_1', '1X_ForsakenCity'),
        ('Maps/LostLevels.bin', 'AREA_10', 'LostLevels'),
    ],
)
def test_level_dialog_key_distinguishes_original_content_from_same_named_mod(
    path: str, vanilla_key: str, mod_key: str
) -> None:
    original = assemble_vanilla_levels((_vanilla_map(path),))[0]
    mod = assemble_mod_levels((_mod_map(path),))[0]
    assert original.dialog_key == vanilla_key
    assert Localizer({}).level_name(original, fallback=True) == f'{{{vanilla_key}}}'
    assert Localizer({}).level_name(mod, fallback=True) == f'{{{mod_key}}}'
    assert mod.dialog_key == mod_key


def test_level_dialog_key_uses_the_assembled_base_path() -> None:
    a_map = _mod_map('Maps/Example/Map.bin')
    b_map = _mod_map('Maps/Example/Map-B.bin')
    assert assemble_mod_levels((a_map, b_map))[0].dialog_key == 'Example_Map'
    assert assemble_mod_levels((b_map,))[0].dialog_key == 'Example_Map_B'


def test_level_names_are_base_names_without_side_formatting() -> None:
    level = Level(
        'Example/Map',
        (
            _mod_map('Maps/Example/Map.bin'),
            _mod_map('Maps/Example/Map-B.bin'),
        ),
    )
    dialogs = {
        'en': CaseFoldDict({'Example_Map': 'English', 'Example_Map_B': 'Remix'}),
        'zh-cn': CaseFoldDict({'Example_Map': '名称'}),
    }
    localizer = Localizer(dialogs, 'zh-cn')
    assert localizer.level_names(level) == {'en': 'English', 'zh-cn': '名称'}
    assert localizer.level_name(level) == '名称'
    assert localizer.level_fallback(level) == '{Example_Map}'
    assert Localizer({}, 'en').level_name(level) is None


def test_level_owns_an_immutable_consecutive_side_tuple() -> None:
    a_map = _mod_map('Maps/Example/Map.bin')
    maps = [a_map]

    level = Level('Example/Map', tuple(maps))
    maps.append(_mod_map('Maps/Example/Map-B.bin'))

    assert level.maps == (a_map,)
    assert level.sides == (LevelSide.A,)
    assert level[LevelSide.A] is a_map
    assert level.map(LevelSide.B) is None
    assert tuple(int(side) for side in LevelSide) == (0, 1, 2)
    with pytest.raises(ValueError, match='between one and three'):
        Level('Example/Map', ())


def test_local_sid_for_map_file_keeps_the_exact_file_stem() -> None:
    b_side_file = ContentPath('Maps/Author/Pack/Map-B.bin')

    assert local_sid_for_map_file(b_side_file) == 'Author/Pack/Map-B'

    with pytest.raises(ValueError, match='Not a map file path'):
        local_sid_for_map_file(ContentPath('Content/Maps/0-Intro.bin'))
    with pytest.raises(ValueError, match='Not a map file path'):
        local_sid_for_map_file(ContentPath('maps/Author/Pack/Map.bin'))


def test_mod_levels_merge_complete_a_b_c_sides() -> None:
    levels = assemble_mod_levels(
        tuple(
            _mod_map(path)
            for path in (
                'Maps/Example/Map.bin',
                'Maps/Example/Map-B.bin',
                'Maps/Example/Map-C.bin',
            )
        )
    )

    assert len(levels) == 1
    assert levels[0].sid == 'Example/Map'
    assert levels[0].dialog_key == 'Example_Map'
    assert levels[0].sides == (LevelSide.A, LevelSide.B, LevelSide.C)


@pytest.mark.parametrize(
    ('a', 'b', 'c'),
    [
        ('1A-ForsakenSite', '1B-ForsakenSite', '1C-ForsakenSite'),
        ('01-Map', '1H-Map', '1X-Map'),
        ('1-Map-A', '1B-Map', '1-Map-C'),
        ('Map-A', 'Map-H', 'Map-X'),
        ('1', '1-B', '1-C'),
    ],
)
def test_mod_levels_match_everest_names_but_keep_the_actual_a_sid(a: str, b: str, c: str) -> None:
    a_map, b_map, c_map = (_mod_map(f'Maps/Pack/{stem}.bin') for stem in (a, b, c))
    other = _mod_map('Maps/Pack/Other.bin')

    levels = assemble_mod_levels((c_map, other, b_map, a_map))

    assert levels == [Level(f'Pack/{a}', (a_map, b_map, c_map)), Level('Pack/Other', (other,))]


@pytest.mark.parametrize(
    'paths',
    [
        ('Pack/1A-Map', 'Other/1B-Map', 'Pack/2B-Map', 'Pack/1B-map', 'Pack/1b-Map'),
        ('Pack/1A-Map', 'Pack/1C-Map'),
        ('Pack/1B-Map', 'Pack/1C-Map'),
        ('Pack/1-Map', 'Pack/1A-Map', 'Pack/1B-Map'),
        ('Pack/1A-Map', 'Pack/1B-Map', 'Pack/1-Map-B'),
    ],
)
def test_mod_levels_keep_unmatched_or_ambiguous_numbered_sides(paths: tuple[str, ...]) -> None:
    maps = tuple(_mod_map(f'Maps/{path}.bin') for path in paths)

    assert assemble_mod_levels(maps) == [
        Level(path, (asset,)) for path, asset in zip(paths, maps, strict=True)
    ]


def test_mod_levels_keep_incomplete_side_combinations_independent() -> None:
    levels = assemble_mod_levels(
        _mod_map(path)
        for path in (
            'Maps/Example/Map.bin',
            'Maps/Example/Map-C.bin',
            'Maps/Example/Other-B.bin',
            'Maps/Example/Other-C.bin',
        )
    )

    assert [level.sid for level in levels] == [
        'Example/Map',
        'Example/Map-C',
        'Example/Other-B',
        'Example/Other-C',
    ]
    assert all(level.sides == (LevelSide.A,) for level in levels)


def test_mod_level_assembly_does_not_depend_on_a_side_preceding_b_side() -> None:
    levels = assemble_mod_levels(
        (_mod_map('Maps/Example/Map-B.bin'), _mod_map('Maps/Example/Map.bin'))
    )

    assert len(levels) == 1
    assert levels[0].sides == (LevelSide.A, LevelSide.B)


def test_vanilla_levels_merge_h_and_x_files_by_level() -> None:
    levels = assemble_vanilla_levels(
        tuple(
            _vanilla_map(path)
            for path in (
                'Maps/1-ForsakenCity.bin',
                'Maps/1H-ForsakenCity.bin',
                'Maps/1X-ForsakenCity.bin',
            )
        )
    )

    assert len(levels) == 1
    assert levels[0].sid == 'Celeste/1-ForsakenCity'
    assert levels[0].dialog_key == 'AREA_1'
    assert levels[0].sides == (LevelSide.A, LevelSide.B, LevelSide.C)


def test_vanilla_levels_keep_a_c_combination_independent() -> None:
    levels = assemble_vanilla_levels(
        (
            _vanilla_map('Maps/1-ForsakenCity.bin'),
            _vanilla_map('Maps/1X-ForsakenCity.bin'),
        )
    )

    assert [level.sid for level in levels] == [
        'Celeste/1-ForsakenCity',
        'Celeste/1X-ForsakenCity',
    ]
    assert all(level.sides == (LevelSide.A,) for level in levels)


def test_collab_lobby_identity_excludes_only_the_prologue() -> None:
    level = Level(
        'Example/0-Lobbies/1-Beginner',
        (_mod_map('Maps/Example/0-Lobbies/1-Beginner.bin'),),
    )

    assert collab.is_lobby_sid(level.sid, ('Example',))
    assert not collab.is_lobby_sid('Example/0-Lobbies/0-Prologue', ('Example',))


def test_journal_refs_preserve_source_order_and_report_invalid_triggers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / 'Maps/Example/0-Lobbies/1-Beginner.bin'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'map')
    mod = LocalMod(tmp_path)
    loaded_map = ModMap(ContentPath('Maps/Example/0-Lobbies/1-Beginner.bin'), mod)
    triggers = (
        *(
            MapElement('CollabUtils2/JournalTrigger', {'levelset': value}, ())
            for value in (
                'Example/1-Beginner',
                '',
                'Example/1-Beginner',
                'Example/2-Advanced',
            )
        ),
        MapElement('CollabUtils2/JournalTrigger', {}, ()),
    )
    monkeypatch.setattr(
        'berries.game.map_data.source.parse_map_bin',
        lambda *_args, **_kwargs: MapData('Example', MapElement('Map', {}, triggers)),
    )

    assert collab.JournalRefs.from_map(loaded_map) == collab.JournalRefs(
        ('Example/1-Beginner', 'Example/2-Advanced'),
        2,
    )


def test_journal_refs_normalize_invalid_content_source(tmp_path: Path) -> None:
    archive = tmp_path / 'Example.zip'
    archive.write_bytes(b'not a zip')
    mod = LocalMod(archive)
    loaded_map = ModMap(ContentPath('Maps/Example/0-Lobbies/1-Beginner.bin'), mod)

    with pytest.raises(ValueError, match='Invalid content source for map'):
        collab.JournalRefs.from_map(loaded_map)
