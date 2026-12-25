"""Assemble active map assets into community-facing levels and sides."""

import re
from dataclasses import dataclass
from enum import IntEnum
from itertools import islice
lazy from collections.abc import Iterable, Iterator

from .content import validate_map_file_path
from .dialog_keys import map_file_key
from .maps import VanillaMap
lazy from .content import ContentPath
lazy from .maps import Map

_MOD_MAP_PATTERN = re.compile(
    r'(?:(?P<order>\d+)(?P<prefix>[ABCHX]?)-)?(?P<name>.+?)(?:-(?P<suffix>[ABCHX]?))?'
)
_VANILLA_MAP_PATTERN = re.compile(r'(?P<level>\d+)(?P<side>[HX])?-(?P<name>.+)')
_LOST_LEVELS_STEM = 'LostLevels'
_LOST_LEVELS_LEVEL = '10'


class LevelSide(IntEnum):
    """A playable side's zero-based position in a Level's ordered map sequence."""

    A = 0
    B = 1
    C = 2

    @classmethod
    def get(cls, marker: str) -> LevelSide | None:
        """Look up a filename marker, accepting H/X for B/C and returning None if unknown."""
        match marker:
            case 'A':
                return cls.A
            case 'B' | 'H':
                return cls.B
            case 'C' | 'X':
                return cls.C
            case _:
                return None


type MapKey = tuple[str, LevelSide]
type LevelRef = tuple[Level, LevelSide]


@dataclass(frozen=True, slots=True)
class Level:
    """One Campaign level containing consecutive A/B/C map assets."""

    sid: str
    maps: tuple[Map, ...]
    is_lobby: bool = False

    def __post_init__(self) -> None:
        if not 1 <= len(self.maps) <= len(LevelSide):
            raise ValueError('A level must have between one and three Side maps.')

    @property
    def dialog_key(self) -> str:
        """Return the assembled base map's key, or the original game's AREA key."""
        base_map = self.maps[0]
        if isinstance(base_map, VanillaMap):
            stem = base_map.file_path.stem
            if stem == _LOST_LEVELS_STEM:
                return f'AREA_{_LOST_LEVELS_LEVEL}'
            if (match := _VANILLA_MAP_PATTERN.fullmatch(stem)) is not None:
                return f'AREA_{match["level"]}'
        return map_file_key(base_map.file_path)

    @property
    def sides(self) -> tuple[LevelSide, ...]:
        """Return the consecutive Sides occupied by this Level."""
        return tuple(islice(LevelSide, len(self.maps)))

    def __getitem__(self, side: LevelSide) -> Map:
        return self.maps[side]

    def map(self, side: LevelSide) -> Map | None:
        """Return the active map occupying ``side``, if present."""
        return self.maps[side] if side < len(self.maps) else None


def local_sid_for_map_file(map_file: ContentPath) -> str:
    """Infer an exact SID candidate from one isolated local map file."""
    validate_map_file_path(map_file)
    return '/'.join(map_file.with_suffix('').parts[1:])


@dataclass(frozen=True, slots=True)
class ModMapName:
    """Parts of one file stem, before matching it to other maps in the LevelSet."""

    order_text: str
    name: str
    local_side: LevelSide

    @property
    def order(self) -> int | None:
        """Compare orders like Everest's Int32.TryParse, even for long ZIP names."""
        if not self.order_text or not self.order_text.isascii():
            return None
        number = self.order_text.lstrip('0') or '0'
        if len(number) > 10 or (value := int(number)) > 2_147_483_647:
            return None
        return value

    def local_base_stems(self) -> Iterator[str]:
        """Suggest A-side spellings with the same digits for an isolated B/C file."""
        base = f'{self.order_text}-{self.name}' if self.order_text else self.name
        candidates = [base, f'{base}-A']
        if self.order_text:
            candidates.append(f'{self.order_text}A-{self.name}')
        for stem in candidates:
            # For example, "1-B" cannot be the A side of "1C-B".
            parsed = parse_mod_name(stem)
            if (
                parsed.local_side is LevelSide.A
                and parsed.order == self.order
                and parsed.name == self.name
            ):
                yield stem


def parse_mod_name(stem: str) -> ModMapName:
    """Match Everest's AreaData.ParseName without rewriting the asset's SID."""
    match = _MOD_MAP_PATTERN.fullmatch(stem)
    if match is None:
        return ModMapName('', stem, LevelSide.A)
    digits, prefix, name, suffix = match.groups('')
    marker = prefix or suffix
    if digits and not marker and len(name) == 1 and (side := LevelSide.get(name)) is not None:
        # In "1-B", 1 is the name of the level, not its order.
        return ModMapName('', digits, side)
    side = LevelSide.get(marker) if marker else None
    return ModMapName(digits, name, LevelSide.A if side is None else side)


def assemble_mod_levels(maps: Iterable[Map]) -> list[Level]:
    """Group matching Everest names, keeping ambiguous and orphaned maps independent."""
    groups: dict[tuple[ContentPath, int | None, str], dict[LevelSide, list[Map]]] = {}
    positions: dict[ContentPath, int] = {}
    for i, asset in enumerate(maps):
        positions[asset.file_path] = i
        parsed = parse_mod_name(asset.file_path.stem)
        group = groups.setdefault((asset.campaign_dir, parsed.order, parsed.name), {})
        group.setdefault(parsed.local_side, []).append(asset)

    levels: list[Level] = []
    for group in groups.values():
        sides: list[Map] = []
        for side in LevelSide:
            candidates = group.get(side)
            if not candidates or len(candidates) != 1:
                break
            sides.append(candidates[0])
            del group[side]
        if sides:
            levels.append(_mod_level(tuple(sides)))
        levels.extend(_mod_level((asset,)) for assets in group.values() for asset in assets)
    levels.sort(key=lambda level: min(positions[asset.file_path] for asset in level.maps))
    return levels


def assemble_vanilla_levels(maps: Iterable[Map]) -> list[Level]:
    """Assemble original Game maps using Celeste's numeric H/X naming convention."""
    grouped: dict[str, dict[LevelSide, Map]] = {}
    level_keys: dict[str, str] = {}
    independent: list[Level] = []
    for map_asset in maps:
        path = map_asset.file_path
        stem = path.stem
        if stem == _LOST_LEVELS_STEM:
            level_id = _LOST_LEVELS_LEVEL
            sid_stem = stem
            side = LevelSide.A
        elif (match := _VANILLA_MAP_PATTERN.fullmatch(stem)) is not None:
            level_id = match['level']
            sid_stem = f'{level_id}-{match["name"]}'
            marker = match['side']
            side = LevelSide.get(marker) if marker is not None else None
            if side is None:
                side = LevelSide.A
        else:
            independent.append(
                Level(
                    sid=local_sid_for_map_file(path),
                    maps=(map_asset,),
                )
            )
            continue
        grouped.setdefault(level_id, {})[side] = map_asset
        level_keys[level_id] = f'Celeste/{sid_stem}'
    levels: list[Level] = []
    for level_id, entries in grouped.items():
        a_side = entries.get(LevelSide.A)
        b_side = entries.get(LevelSide.B)
        consumed: set[LevelSide] = set()
        if a_side is not None:
            side_maps = [a_side]
            consumed.add(LevelSide.A)
            if b_side is not None:
                side_maps.append(b_side)
                consumed.add(LevelSide.B)
                if (c_side := entries.get(LevelSide.C)) is not None:
                    side_maps.append(c_side)
                    consumed.add(LevelSide.C)
            levels.append(Level(sid=level_keys[level_id], maps=tuple(side_maps)))
        independent.extend(
            Level(
                sid=f'Celeste/{map_asset.file_path.stem}',
                maps=(map_asset,),
            )
            for side, map_asset in entries.items()
            if side not in consumed
        )
    levels.extend(independent)
    return levels


def _mod_level(maps: tuple[Map, ...]) -> Level:
    return Level(
        sid=local_sid_for_map_file(maps[0].file_path),
        maps=maps,
    )
