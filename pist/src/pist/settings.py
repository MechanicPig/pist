"""Local non-secret settings persisted in Pist's writable ``.pist`` directory."""

lazy from pathlib import Path
lazy from typing import Annotated

from pydantic import BaseModel, ValidationError
lazy from pydantic import Field

lazy from berries.pydantic_types import NonEmptyStr

from .local_config import replace_local_text
from .paths import PIST_DIR

SETTINGS_PATH = PIST_DIR / 'settings.json'

type ColumnWidth = Annotated[int, Field(strict=True, gt=0)]


class RecordListMaxWidths(BaseModel, frozen=True, extra='forbid'):
    """Record column widths and text limits measured in terminal display cells."""

    record_number: ColumnWidth = 6
    map_name: ColumnWidth = 40
    mod_name: ColumnWidth = 32
    status: ColumnWidth = 12
    save_slot: ColumnWidth = 6
    sync_state: ColumnWidth = 10
    confirmed_at: ColumnWidth = 19


class PistSettings(BaseModel, frozen=True, extra='forbid'):
    """Persisted local presentation settings for pist."""

    theme: NonEmptyStr = 'textual-dark'
    dialog_lang: NonEmptyStr = 'zh-cn'
    game_dir: Path | None = None
    smartsheet_url: str | None = None
    record_list_max_widths: RecordListMaxWidths = RecordListMaxWidths()


class SettingsStore:
    """Load and save presentation settings without mixing them with credentials."""

    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self._path = path

    def load(self) -> PistSettings:
        if not self._path.is_file():
            return PistSettings()
        try:
            return PistSettings.model_validate_json(self._path.read_text(encoding='utf-8'))
        except (OSError, ValidationError) as error:
            raise ValueError(f'Invalid pist settings file: {self._path!r}') from error

    def save(self, settings: PistSettings) -> None:
        """Replace the settings file only after writing a complete candidate."""
        replace_local_text(self._path, settings.model_dump_json(indent=2))
