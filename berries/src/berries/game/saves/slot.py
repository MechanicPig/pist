"""Numbered save locations; selecting a format performs one independent read."""

from pathlib import Path
from stat import S_ISLNK, S_ISREG
from typing import Protocol
lazy from typing import ClassVar

from pydantic import TypeAdapter

lazy from berries.types import StrPath

from .files.main import MainSave
from .files.mod_backup import ModBackupSave
from .paths import (
    SlotNumber,
    mod_save_data_path,
    mod_save_path,
    parse_mod_session_name,
    save_slot_path,
)
lazy from .conflicts import CampaignConflictResolver, LevelConflictResolver
lazy from .files.save import ModSave

_SLOT_NUMBER = TypeAdapter(SlotNumber)


class _ModSaveFormat[**P, T: ModSave](Protocol):
    module_name: ClassVar[str]

    @classmethod
    def read(cls, file: Path, /, *args: P.args, **kwargs: P.kwargs) -> T: ...


class SaveSlot:
    """A location, not an eagerly loaded group of documents."""

    def __init__(self, saves_dir: StrPath, number: int) -> None:
        self._number = _SLOT_NUMBER.validate_python(number)
        self._saves_dir = Path(saves_dir)

    @property
    def number(self) -> int:
        return self._number

    @property
    def saves_dir(self) -> Path:
        return self._saves_dir

    def __eq__(self, other: object) -> bool:
        if type(other) is not type(self):
            return NotImplemented
        return self.number == other.number and self.saves_dir == other.saves_dir

    def __hash__(self) -> int:
        return hash((self.number, self.saves_dir))

    def __repr__(self) -> str:
        return f'SaveSlot({self.number})'

    def __bool__(self) -> bool:
        path = save_slot_path(self.saves_dir, self.number)
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        if S_ISREG(info.st_mode) or S_ISLNK(info.st_mode):
            return True
        raise ValueError(f'Expected a main save file: {path!r}.')

    def main(
        self,
        *,
        strict: bool = True,
        on_campaign_conflict: CampaignConflictResolver | None = None,
        on_level_conflict: LevelConflictResolver | None = None,
    ) -> MainSave:
        return MainSave.read(
            save_slot_path(self.saves_dir, self.number),
            strict=strict,
            on_campaign_conflict=on_campaign_conflict,
            on_level_conflict=on_level_conflict,
        )

    def backup(
        self,
        *,
        strict: bool = True,
        on_campaign_conflict: CampaignConflictResolver | None = None,
        on_level_conflict: LevelConflictResolver | None = None,
    ) -> ModBackupSave:
        return ModBackupSave.read(
            mod_save_data_path(self.saves_dir, self.number),
            strict=strict,
            on_campaign_conflict=on_campaign_conflict,
            on_level_conflict=on_level_conflict,
        )

    def mod[**P, T: ModSave](
        self, save_type: type[_ModSaveFormat[P, T]], /, *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """Locate a Mod save, forwarding its parser arguments through read()."""
        path = mod_save_path(self.saves_dir, self.number, save_type.module_name)
        return save_type.read(path, *args, **kwargs)

    def mod_session_paths(self) -> dict[str, Path]:
        """Discover this slot's default Mod session files without reading them.

        Return a fresh module-name/path mapping in filename order. Matching follows
        host Path rules; names retain their spelling. Ignore other slots, backup
        extensions and directories. A missing/inaccessible directory raises the
        native I/O error, rather than pretending the group is empty.
        """
        result: dict[str, Path] = {}
        for path in sorted(self.saves_dir.iterdir()):
            name = parse_mod_session_name(path.name, self.number)
            if name is None:
                continue
            info = path.lstat()
            if S_ISREG(info.st_mode) or S_ISLNK(info.st_mode):
                result[name] = path
        return result
