"""Explicit in-memory save operations; no implicit file I/O or backups."""

from .edit import (
    GoldenberryIDs as GoldenberryIDs,
    clear_campaign_progress as clear_campaign_progress,
    clear_level_progress as clear_level_progress,
    clear_map_progress as clear_map_progress,
    correct_map_progress as correct_map_progress,
    is_empty_campaign_progress as is_empty_campaign_progress,
    is_empty_level_progress as is_empty_level_progress,
    is_empty_map_progress as is_empty_map_progress,
    is_in_progress as is_in_progress,
    restore_mod_progress as restore_mod_progress,
)
from .poem import DEFAULT_POEM_ID as DEFAULT_POEM_ID, PoemID as PoemID, PoemIDs as PoemIDs
from .summit_gems import CustomSummitGemIDs as CustomSummitGemIDs
from .transfer import (
    TransferMode as TransferMode,
    copy_campaign_progress as copy_campaign_progress,
    copy_level_progress as copy_level_progress,
    copy_map_progress as copy_map_progress,
    move_campaign_progress as move_campaign_progress,
    move_level_progress as move_level_progress,
    move_map_progress as move_map_progress,
)

__all__ = [
    'DEFAULT_POEM_ID',
    'CustomSummitGemIDs',
    'GoldenberryIDs',
    'PoemID',
    'PoemIDs',
    'TransferMode',
    'clear_campaign_progress',
    'clear_level_progress',
    'clear_map_progress',
    'copy_campaign_progress',
    'copy_level_progress',
    'copy_map_progress',
    'correct_map_progress',
    'is_empty_campaign_progress',
    'is_empty_level_progress',
    'is_empty_map_progress',
    'is_in_progress',
    'move_campaign_progress',
    'move_level_progress',
    'move_map_progress',
    'restore_mod_progress',
]
