"""Formatting helpers for the campaign and map catalog."""

lazy from collections.abc import Iterable

from rich.text import Text

from berries.game import levels
from berries.game.duration import GAME_TIMER_SECONDS_FORMAT
from berries.game.localizer import Localizer
from pist import map_names
from pist.save_progress import is_recorded
lazy from berries.game import campaigns
lazy from berries.game.localizer import LocalizedDialogs
lazy from pist.saves import SaveProgress


def _add_line(text: Text, label: str, value: object) -> None:
    text.append(f'{label}: ', style='bold')
    text.append(str(value))
    text.append('\n')


def maps_by_path(
    maps: Iterable[levels.LevelRef],
) -> tuple[levels.LevelRef, ...]:
    """Return maps in a stable path order for ordinary campaigns."""
    return tuple(
        sorted(
            maps,
            key=lambda item: item[0][item[1]].file_path.as_posix().casefold(),
        )
    )


def map_detail_lines(
    level: levels.Level,
    side: levels.LevelSide,
    lang: str,
    dialogs: LocalizedDialogs,
    source_name: str,
) -> Text:
    """Render slot-independent secondary information for one map item."""
    text = Text()
    loaded_map = level[side]
    map_info = loaded_map
    if (english := map_names.english_name(level, side, dialogs, lang)) is not None:
        text.append(f'  英文: {english}\n', style='dim')
    text.append(f'  来源: {source_name}\n', style='dim')
    text.append(f'  文件: {map_info.file_path}\n', style='dim')
    text.rstrip()
    return text


def map_save_stats(sid: str, side: levels.LevelSide, save_slot: SaveProgress | None) -> Text:
    """Render only the slot-dependent statistics, independently of map metadata."""
    text = Text()
    if save_slot is not None:
        stats = save_slot.get_map_stats(sid, side)
        if stats is None or not is_recorded(stats):
            text.append(f'  存档 {save_slot.number}: 无记录', style='dim')
        else:
            time_played = format(stats.time_played, GAME_TIMER_SECONDS_FORMAT)
            completed = '，已通关' if stats.completed else ''
            text.append(
                f'  存档 {save_slot.number}: 用时 {time_played}，死亡 {stats.deaths}{completed}',
                style='green',
            )
    return text


def map_title(
    level: levels.Level,
    side: levels.LevelSide,
    lang: str,
    dialogs: LocalizedDialogs,
    *,
    marker: str = '• ',
) -> Text:
    """Render a map title, marking only its non-default side."""
    name = Localizer(dialogs, lang).level_name(level, fallback=True)
    if side is levels.LevelSide.A:
        return Text(f'{marker}{name}')
    text = Text(f'{marker}{name} ')
    text.append(f'[{side.name}面]', style='bright_black')
    return text


def format_campaign_summary(
    campaign: campaigns.Campaign,
    lang: str,
    dialogs: LocalizedDialogs,
    source_names: Iterable[str],
) -> Text:
    """Render the identity and physical sources of one selected campaign."""
    text = Text()
    _add_line(text, '名称', map_names.campaign_name(campaign, dialogs, lang))
    _add_line(text, '路径', campaign.directory)
    _add_line(text, '地图数', campaign.map_count)
    _add_line(text, '来源', '、'.join(dict.fromkeys(source_names)))
    return text
