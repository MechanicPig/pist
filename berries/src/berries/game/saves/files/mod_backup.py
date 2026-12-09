"""Everest's standalone Mod snapshot, not a generic file-backup facility."""

from typing import Self

from berries.game.saves.conflicts import CampaignConflictResolver, LevelConflictResolver
from berries.game.saves.mod_save_data import ModSaveData
from berries.game.saves.unknown import UnknownFieldPolicy

from .xml_file import XmlFile


class ModBackupSave(XmlFile, ModSaveData):
    """Adapt complete backup values to one-shot text and file I/O."""

    @classmethod
    def fromstring(
        cls,
        data: str,
        /,
        *,
        strict: bool = True,
        on_campaign_conflict: CampaignConflictResolver | None = None,
        on_level_conflict: LevelConflictResolver | None = None,
        unknown: UnknownFieldPolicy = 'error',
    ) -> Self:
        return cls.from_xml(
            cls._parse_root(data, 'ModSaveData'),
            strict=strict,
            on_campaign_conflict=on_campaign_conflict,
            on_level_conflict=on_level_conflict,
            unknown=unknown,
        )

    @classmethod
    def frombytes(
        cls,
        data: bytes,
        /,
        *,
        encoding: str | None = None,
        strict: bool = True,
        on_campaign_conflict: CampaignConflictResolver | None = None,
        on_level_conflict: LevelConflictResolver | None = None,
        unknown: UnknownFieldPolicy = 'error',
    ) -> Self:
        return cls.from_xml(
            cls._parse_root(data, 'ModSaveData', encoding=encoding),
            strict=strict,
            on_campaign_conflict=on_campaign_conflict,
            on_level_conflict=on_level_conflict,
            unknown=unknown,
        )
