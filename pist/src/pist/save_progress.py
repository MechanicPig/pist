"""Personal map-progress ranking and cross-slot indexes for browsing and auditing."""

from enum import IntEnum
from functools import cached_property

from berries.game.levels import LevelSide, local_sid_for_map_file, parse_mod_name
from berries.game.saves.progress.level import campaign_name
lazy from berries.game.content import ContentPath
lazy from berries.game.levels import MapKey

from .timing import timed
lazy from .saves import MapStats, SaveProgressReader


class MapProgress(IntEnum):
    """Pist's map-list priority, not a native save-file state."""

    SINGLE_RUN_COMPLETED = 0
    COMPLETED = 1
    ENTERED = 2
    UNRECORDED = 3


def is_recorded(stats: MapStats) -> bool:
    """Treat positive accumulated time as a played map in Pist's workflows."""
    return stats.time_played.total_seconds > 0


def map_progress(stats: MapStats | None) -> MapProgress:
    """Rank a map's recorded statistics for personal list ordering."""
    if stats is None or not is_recorded(stats):
        return MapProgress.UNRECORDED
    if stats.single_run_completed:
        return MapProgress.SINGLE_RUN_COMPLETED
    if stats.completed:
        return MapProgress.COMPLETED
    return MapProgress.ENTERED


class SaveProgressIndex:
    """Lazily rank all save slots for one application workflow.

    The first query reads every available slot once. Results stay fixed until
    refresh(); loading through the borrowed reader does not invalidate this index.
    """

    def __init__(self, reader: SaveProgressReader) -> None:
        self._reader = reader

    def refresh(self) -> None:
        """Discard the index so the next query reads current files."""
        self.__dict__.pop('_progress', None)
        self.__dict__.pop('_base_sids', None)

    def map_progress(self, sid: str, side: LevelSide) -> MapProgress:
        """Return the best cross-slot rank for an exact final SID and side."""
        return self._progress.get((sid, side), MapProgress.UNRECORDED)

    def local_map_progress(self, map_file: ContentPath) -> MapProgress:
        """Rank a Mod file against the saved SIDs when no assembled Level is available.

        An orphan can have its own SID. Do not choose between conflicting histories.
        """
        sid = local_sid_for_map_file(map_file)
        parsed = parse_mod_name(map_file.stem)
        if parsed.local_side is LevelSide.A:
            return self.map_progress(sid, LevelSide.A)
        group = campaign_name(sid), parsed.order, parsed.name
        candidates = self._base_sids.get(group)
        if not candidates:
            return self.map_progress(sid, LevelSide.A)
        if len(candidates) != 1 or (sid, LevelSide.A) in self._progress:
            return MapProgress.UNRECORDED
        (base_sid,) = candidates
        return self.map_progress(base_sid, parsed.local_side)

    @cached_property
    def _base_sids(self) -> dict[tuple[str, int | None, str], set[str]]:
        """Index actual A-side spellings once per save snapshot, including unplayed sides."""
        groups: dict[tuple[str, int | None, str], set[str]] = {}
        for sid in {sid for sid, _ in self._progress}:
            parsed = parse_mod_name(sid.rpartition('/')[2])
            if parsed.local_side is LevelSide.A:
                group = campaign_name(sid), parsed.order, parsed.name
                groups.setdefault(group, set()).add(sid)
        return groups

    @cached_property
    @timed
    def _progress(self) -> dict[MapKey, MapProgress]:
        progress: dict[MapKey, MapProgress] = {}
        for number in self._reader.available_numbers():
            for sid, side, stats in self._reader.load(number).iter_map_stats():
                key = sid, side
                progress[key] = min(progress.get(key, MapProgress.UNRECORDED), map_progress(stats))
        return progress
