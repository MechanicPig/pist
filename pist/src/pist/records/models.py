"""Build and merge locally maintained first-playthrough map records."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
lazy from collections.abc import Mapping
lazy from datetime import date
lazy from typing import Final, Self

from pydantic import BaseModel, Field, HttpUrl, field_serializer, field_validator
lazy from pydantic import NonNegativeInt, PositiveInt

from berries.game import levels
from pist import map_names
from pist.save_progress import is_recorded
lazy from berries.game.duration import Duration
lazy from berries.game.localizer import LocalizedDialogs
lazy from berries.game.mods.scanner import ModSnapshot
lazy from berries.gamebanana import GameBananaCredit, GameBananaSubmission
lazy from pist.entity_stats import MapEntityStats
lazy from pist.saves import MapStats, SaveProgress
lazy from pist.types import CellValue

MAX_RECORD_TICKS = 2**63 - 1

MANUAL_RECORD_FIELD_TITLES = frozenset(
    {
        '体感难度',
        '难度子阶',
        '标注难度',
        '标注难度子阶',
        '起始日期',
        '结束日期',
        '状态',
        'SL使用',
        '评分',
        '备注',
    }
)


class MapRecordProgress(StrEnum):
    """The player-facing completion state inferred for one record draft."""

    COMPLETED_ALL_COLLECTIBLES = 'completed_all_collectibles'
    COMPLETED_MISSING_COLLECTIBLES = 'completed_missing_collectibles'
    PARTIALLY_COMPLETED = 'partially_completed'
    IN_PROGRESS = 'in_progress'
    RAN_BEFORE = 'ran_before'
    NOT_STARTED = 'not_started'

    @property
    def label(self) -> str:
        """Return the concise Chinese label used by the record editor."""
        return MAP_RECORD_PROGRESS_LABELS[self]


MAP_RECORD_PROGRESS_LABELS: Final[Mapping[MapRecordProgress, str]] = {
    MapRecordProgress.COMPLETED_ALL_COLLECTIBLES: '通关（全收集或无收集品）',
    MapRecordProgress.COMPLETED_MISSING_COLLECTIBLES: '通关（未全收集）',
    MapRecordProgress.PARTIALLY_COMPLETED: '部分通关',
    MapRecordProgress.IN_PROGRESS: '进行中',
    MapRecordProgress.RAN_BEFORE: '已跑比',
    MapRecordProgress.NOT_STARTED: '未开始',
}


def map_record_progress(
    stats: MapStats | None,
    entity_stats: MapEntityStats,
    *,
    is_in_progress: bool,
) -> MapRecordProgress:
    """Infer a draft's completion state from native saves and configured entities."""
    if stats is None or not is_recorded(stats):
        return MapRecordProgress.NOT_STARTED
    if stats.single_run_completed:
        all_collected = (
            entity_stats.all_instances_collected('strawberry', stats.collected_strawberries)
            and entity_stats.all_instances_collected('moonberry', stats.collected_strawberries)
            and (not entity_stats.has_stat('cassette') or stats.cassette_collected)
            and (not entity_stats.has_stat('heart') or stats.heart_collected)
        )
        return (
            MapRecordProgress.COMPLETED_ALL_COLLECTIBLES
            if all_collected
            else MapRecordProgress.COMPLETED_MISSING_COLLECTIBLES
        )
    if stats.completed:
        return MapRecordProgress.PARTIALLY_COMPLETED
    return MapRecordProgress.IN_PROGRESS if is_in_progress else MapRecordProgress.RAN_BEFORE


@dataclass(frozen=True)
class RecordMap:
    """Map identifiers available when comparing a scan with a stored record."""

    mod_metadata_name: str | None
    map_file: str | None
    sid: str | None
    side: levels.LevelSide | None
    map_name: str

    def matches(self, other: RecordMap) -> bool:
        """Prefer concrete files. Never accept a label over a conflicting SID or side."""
        if not self.mod_metadata_name or self.mod_metadata_name != other.mod_metadata_name:
            return False
        if self.map_file and other.map_file:
            return self.map_file == other.map_file
        known_sides = self.side is not None and other.side is not None
        if known_sides and self.side != other.side:
            return False
        if self.sid and other.sid:
            if self.sid != other.sid:
                return False
            if known_sides:
                return True
        return bool(self.map_name.strip()) and self.map_name == other.map_name


class MapRecord(BaseModel, frozen=True, extra='forbid'):
    """One locally maintained map record, optionally synchronized to Smart Sheet."""

    created_at: datetime
    local_id: PositiveInt | None = None
    record_number: PositiveInt | None = None
    mod_metadata_name: str | None = None
    mod_name: str | None = None
    mod_url: str | None = None
    mod_updated_at: date | None = None
    credits: tuple[GameBananaCredit, ...] = ()
    map_name: str
    video_url: str | None = None
    map_english_name: str | None = None
    map_file: str | None = None
    sid: str | None = None
    side: levels.LevelSide | None = None
    authors: tuple[str, ...] = ()
    difficulty: str | None = None
    save_slot: NonNegativeInt | None = None
    time_played: Duration | None = None
    deaths: NonNegativeInt | None = None
    completed: bool | None = None
    n_strawberries: NonNegativeInt | None = None
    n_moonberries: NonNegativeInt | None = None
    cassette: bool = False
    heart: str | None = None
    n_main_rooms: PositiveInt | None = None
    status: str | None = None
    tags: tuple[str, ...] = ()
    perceived_difficulty: str | None = None
    perceived_difficulty_tier: str | None = None
    rated_difficulty: str | None = None
    rated_difficulty_tier: str | None = None
    started_at: date | None = None
    finished_at: date | None = None
    save_load_usage: str | None = None
    rating: int | None = Field(default=None, ge=0, le=10)
    notes: str | None = None

    @field_validator('side', mode='before')
    @classmethod
    def parse_side(cls, value: object) -> levels.LevelSide | None:
        """Keep the record protocol's A/B/C names separate from integer positions."""
        if value is None or isinstance(value, levels.LevelSide):
            return value
        if isinstance(value, str) and (side := levels.LevelSide.__members__.get(value)) is not None:
            return side
        raise ValueError('Expected side A, B or C.')

    @field_serializer('side', when_used='json')
    def serialize_side(self, side: levels.LevelSide | None) -> str | None:
        return None if side is None else side.name

    @field_validator('time_played')
    @classmethod
    def validate_record_time(cls, value: Duration | None) -> Duration | None:
        """Require an exact nonnegative duration representable by SQLite integer ticks."""
        if value is not None and not 0 <= value.to_dotnet_ticks() <= MAX_RECORD_TICKS:
            raise ValueError('用时必须为非负值，且不超过记录存储范围。')
        return value

    @field_validator('video_url', 'mod_url')
    @classmethod
    def validate_http_url(cls, value: str | None) -> str | None:
        """Accept an optional HTTP(S) link without rewriting its spelling."""
        if value is not None:
            # Validate the external URL, but retain the user's original spelling.
            _ = HttpUrl(value)
        return value

    @property
    def map_identity(self) -> RecordMap:
        return RecordMap(self.mod_metadata_name, self.map_file, self.sid, self.side, self.map_name)

    def with_saved_fields(self, saved: MapRecord) -> Self:
        """Reuse human-entered values while retaining freshly read map and save data."""
        if not self.map_identity.matches(saved.map_identity):
            raise ValueError('Cannot merge records for different Mods or maps.')

        return self.model_copy(
            update={
                'local_id': saved.local_id,
                'record_number': saved.record_number,
                'created_at': saved.created_at,
                'map_name': saved.map_name,
                'mod_name': saved.mod_name,
                'mod_url': saved.mod_url,
                'video_url': saved.video_url,
                'authors': saved.authors,
                'difficulty': saved.difficulty,
                'mod_updated_at': saved.mod_updated_at,
                'status': saved.status,
                'tags': saved.tags,
                'perceived_difficulty': saved.perceived_difficulty,
                'perceived_difficulty_tier': saved.perceived_difficulty_tier,
                'rated_difficulty': saved.rated_difficulty,
                'rated_difficulty_tier': saved.rated_difficulty_tier,
                'started_at': saved.started_at,
                'finished_at': saved.finished_at,
                'save_load_usage': saved.save_load_usage,
                'rating': saved.rating,
                'notes': saved.notes,
            }
        )


def create_map_record(
    level: levels.Level,
    side: levels.LevelSide,
    *,
    mod: ModSnapshot | None,
    save_slot: SaveProgress,
    gamebanana: GameBananaSubmission | None = None,
    authors: tuple[str, ...] = (),
    lang: str = 'zh-cn',
    dialogs: LocalizedDialogs | None = None,
    statistics: Mapping[str, CellValue | date] | None = None,
    now: datetime | None = None,
) -> MapRecord:
    """Build a local record from one selected Mod map."""
    if mod is None:
        raise TypeError('Cannot create a local record for a vanilla map.')
    map_info = level[side]
    stats = save_slot.get_map_stats(level.sid, side)
    recorded_stats = stats if stats is not None and is_recorded(stats) else None
    elapsed = recorded_stats.time_played if recorded_stats is not None else None
    current_dialogs = {} if dialogs is None else dialogs
    map_name = map_names.display_name(level, side, current_dialogs, lang)
    record = MapRecord(
        created_at=now or datetime.now(tz=UTC),
        mod_metadata_name=mod.primary.name,
        mod_name=gamebanana.name if gamebanana is not None else None,
        mod_url=gamebanana.page_url if gamebanana is not None else None,
        mod_updated_at=gamebanana.latest_update_added_time.astimezone().date()
        if gamebanana is not None
        else None,
        credits=gamebanana.credits if gamebanana is not None else (),
        map_name=map_name,
        map_english_name=map_names.english_name(level, side, current_dialogs, lang),
        map_file=map_info.file_path.as_posix(),
        sid=level.sid,
        side=side,
        authors=authors,
        save_slot=save_slot.number,
        time_played=elapsed,
        deaths=recorded_stats.deaths if recorded_stats is not None else None,
        completed=recorded_stats.completed if recorded_stats is not None else None,
    )
    if not statistics:
        return record
    return MapRecord.model_validate({**record.model_dump(), **statistics})
