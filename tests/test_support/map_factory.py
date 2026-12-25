"""Factories for assembled Level sides in tests."""

from pathlib import Path
lazy from typing import Literal

from berries.game.content import ContentPath
from berries.game.levels import Level, LevelSide, local_sid_for_map_file, parse_mod_name
from berries.game.maps import ModMap, VanillaMap
lazy from berries.game.levels import LevelRef
lazy from berries.game.mods import LocalMod


def make_level_side(
    *,
    file_path: str,
    sid: str | None = None,
    side: Literal['B', 'C'] | None = None,
    mod: LocalMod | None = None,
) -> LevelRef:
    """Build one simplified Level/Side selection without running catalog assembly."""
    path = ContentPath(file_path)
    parsed = parse_mod_name(path.stem)
    level_side = parsed.local_side if side is None else LevelSide[side]
    base_file = path
    if level_side is not LevelSide.A:
        base_file = path.with_stem(next(parsed.local_base_stems()))
    loaded_map = VanillaMap(path, Path('Content')) if mod is None else ModMap(path, mod)
    base_map = VanillaMap(base_file, Path('Content')) if mod is None else ModMap(base_file, mod)
    level = Level(
        sid=sid or local_sid_for_map_file(base_file),
        maps=(base_map,) * level_side + (loaded_map,),
    )
    return level, level_side
