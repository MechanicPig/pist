"""Save locations, editable domain data and explicit file access."""

from .conflicts import (
    CampaignConflictContext as CampaignConflictContext,
    CampaignConflictResolver as CampaignConflictResolver,
    LevelConflictContext as LevelConflictContext,
    LevelConflictResolver as LevelConflictResolver,
)
from .directory import SavesDir as SavesDir, SaveSlots as SaveSlots
from .errors import (
    BadProgressSave as BadProgressSave,
    ProgressConflictError as ProgressConflictError,
    UnresolvedLevelIdentityError as UnresolvedLevelIdentityError,
    UnsupportedProgressError as UnsupportedProgressError,
)
from .lazy_session import LazySession as LazySession
from .main_save_data import MainSaveData as MainSaveData
from .mod_save_data import ModSaveData as ModSaveData
from .mod_sessions import (
    clear_mod_sessions as clear_mod_sessions,
    copy_mod_sessions as copy_mod_sessions,
    move_mod_sessions as move_mod_sessions,
)
from .partition import ProgressPartition as ProgressPartition
from .paths import (
    MOD_SAVE_DATA_SUFFIX as MOD_SAVE_DATA_SUFFIX,
    SAVE_EXT as SAVE_EXT,
    SAVES_DIRNAME as SAVES_DIRNAME,
    mod_save_data_path as mod_save_data_path,
    mod_save_path as mod_save_path,
    mod_session_path as mod_session_path,
    save_slot_path as save_slot_path,
    settings_dir as settings_dir,
)
from .progress.campaign import CampaignProgress as CampaignProgress
from .progress.level import LevelProgress as LevelProgress
from .progress.map import MapProgress as MapProgress, PersonalBests as PersonalBests
from .progress.map_ref import MapRef as MapRef
from .progress.members import (
    CampaignMembers as CampaignMembers,
    CombinedLevelIndex as CombinedLevelIndex,
    LevelIndex as LevelIndex,
    LevelMembers as LevelMembers,
)
from .progress.session import Session as Session
from .progress.views import (
    ModsProgressView as ModsProgressView,
    VanillaProgressView as VanillaProgressView,
)
from .rooms import RoomStats as RoomStats, room_key as room_key
from .slot import SaveSlot as SaveSlot
from .unknown import (
    UnknownSaveFieldError as UnknownSaveFieldError,
    UnknownSaveFieldWarning as UnknownSaveFieldWarning,
    unknown_fields_context as unknown_fields_context,
)
