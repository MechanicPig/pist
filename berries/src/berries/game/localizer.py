"""Language selection for any Dialog key and domain-specific name resolution."""

import re
from collections.abc import Mapping

import regex

from . import dialog_keys
from .campaigns import Campaign
from .content import ContentPath, validate_map_file_path
from .dialog.types import Dialog, FrozenDialog
from .levels import Level, LevelSide

type LocalizedDialogs = Mapping[str, Dialog | FrozenDialog]
"""Language code to finalized text, with case-insensitive Dialog key lookup."""

type Translations = dict[str, str]

# Everest's SpacedPascalCase checks .NET character categories on UTF-16 code units.
_PASCAL_CASE_BOUNDARY = regex.compile(
    r'(?<=[\p{Ll}&&[\u0000-\uffff]])(?=[\p{Lu}&&[\u0000-\uffff]])', regex.VERSION1
)


def select_translation(translations: Mapping[str, str], lang: str = 'en') -> str | None:
    """Select the requested language, falling back only to English."""
    if (text := translations.get(lang)) is not None:
        return text
    return translations.get('en') if lang != 'en' else None


def default_map_name(map_file: ContentPath) -> str:
    """Build a readable fallback from the complete Maps-relative file path."""
    validate_map_file_path(map_file)
    return '_'.join(
        re.sub(r'(?<=[a-z])([A-Z])', r' \1', re.sub(r'[^\w]', '_', part))
        for part in map_file.with_suffix('').parts[1:]
    )


def default_campaign_name(campaign_dir: ContentPath) -> str:
    """Return Everest's untranslated name for a Maps-relative campaign directory."""
    return _campaign_fallback(dialog_keys.campaign_dir_key(campaign_dir))


def _campaign_fallback(base_key: str) -> str:
    if not base_key:
        return '{levelset_}'
    return _PASCAL_CASE_BOUNDARY.sub(' ', base_key)


class Localizer:
    """Query any Dialog text using language preferences, with game-name conveniences.

    Each language supplies a case-insensitive mapping of Dialog keys to text.
    Lookups borrow these mappings and see subsequent changes. Non-English queries
    fall back to English.
    Empty translations remain distinct from missing keys.
    """

    def __init__(self, dialogs: LocalizedDialogs, lang: str = 'en') -> None:
        self.dialogs = dialogs
        self.lang = lang

    @property
    def languages(self) -> tuple[str, ...]:
        """Return the selected language followed by English, without duplicates."""
        return ('en',) if self.lang == 'en' else (self.lang, 'en')

    def select(self, translations: Mapping[str, str]) -> str | None:
        """Select a translation using this localizer's language and English fallback."""
        return select_translation(translations, self.lang)

    def translations(self, key: str) -> Translations:
        """Return all written translations of a Dialog key, including empty values."""
        return {
            lang: value
            for lang, entries in self.dialogs.items()
            if (value := entries.get(key)) is not None
        }

    def get(self, key: str, default: str | None = None) -> str | None:
        """Select any key's text; use default only when no translation exists.

        Query the selected language, then English if it is a different language.
        A written empty string is a translation and does not use the default.
        """
        for lang in self.languages:
            if (entries := self.dialogs.get(lang)) is not None and (
                text := entries.get(key)
            ) is not None:
                return text
        return default

    def level_names(self, level: Level) -> Translations:
        """Return a final Level's base names without side labels."""
        return self.translations(level.dialog_key)

    @staticmethod
    def level_fallback(level: Level) -> str:
        """Return the assembled Level's base-file fallback name."""
        return default_map_name(level[LevelSide.A].file_path)

    def level_name(self, level: Level) -> str | None:
        """Return a Level's localized base name, or None if it is missing."""
        return self.get(level.dialog_key)

    def _campaign_names(self, keys: tuple[str, ...]) -> Translations:
        names: Translations = {}
        for lang, entries in self.dialogs.items():
            for key in keys:
                if (name := entries.get(key)) is not None:
                    names[lang] = name
                    break
        return names

    def collab_names(self, collab_id: str) -> Translations:
        """Resolve a collection title through its canonical lobby LevelSet keys."""
        base_key = dialog_keys.collab_campaign_key(collab_id)
        return self._campaign_names(dialog_keys.campaign_keys(base_key))

    def collab_name(self, collab_id: str) -> str | None:
        """Return the localized name of a Collab, or None if it is missing."""
        base_key = dialog_keys.collab_campaign_key(collab_id)
        return self._campaign_name(dialog_keys.campaign_keys(base_key))

    def campaign_names(self, campaign: Campaign) -> Translations:
        """Return written LevelSet names by language, without language fallback."""
        return self._campaign_names(campaign.dialog_keys)

    @staticmethod
    def campaign_fallback(campaign: Campaign) -> str:
        """Return the campaign name Everest uses when its translations are missing."""
        return _campaign_fallback(campaign.dialog_key)

    def campaign_name(self, campaign: Campaign) -> str | None:
        """Return the localized campaign name, or None if no translation exists.

        Look up each candidate in the selected language and English before trying
        the next candidate. An empty translation counts as a match.
        """
        return self._campaign_name(campaign.dialog_keys)

    def _campaign_name(self, keys: tuple[str, ...]) -> str | None:
        for key in keys:
            if (name := self.get(key)) is not None:
                return name
        return None
