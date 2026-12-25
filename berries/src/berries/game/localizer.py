"""Language selection for any Dialog key and domain-specific name resolution."""

from typing import overload
lazy from collections.abc import Iterable, Mapping, Sequence
lazy from typing import Literal

import regex
lazy from collex import CaseFoldMapping

from . import dialog, dialog_keys
lazy from .campaigns import Campaign
lazy from .content import ContentPath
lazy from .levels import Level

type LocalizedDialogs = Mapping[str, CaseFoldMapping[str]]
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


def _missing_text(key: str) -> str:
    """Format the missing translation marker used by Everest's Dialog.Clean."""
    prefix = '' if dialog.is_identifier(key, ascii=True) else '<INVALID> '
    return f'{prefix}{{{key}}}'


def default_map_name(map_file: ContentPath) -> str:
    """Return the missing Dialog marker for an individual Mod map file."""
    return _missing_text(dialog_keys.map_file_key(map_file))


def default_campaign_name(campaign_dir: ContentPath) -> str:
    """Return Everest's untranslated name for a Maps-relative campaign directory."""
    return _campaign_fallback(dialog_keys.campaign_dir_key(campaign_dir))


def _campaign_fallback(base_key: str) -> str:
    if not base_key:
        return _missing_text('levelset_')
    return _PASCAL_CASE_BOUNDARY.sub(' ', base_key)


class Localizer:
    """Query any Dialog text using language preferences, with game-name conveniences.

    Each language supplies a case-insensitive mapping of Dialog keys to text.
    Lookups borrow these mappings and see subsequent changes. Non-English queries
    fall back to English.
    Single-name queries return None for missing translations unless fallback=True.
    Explicitly empty translations are always returned unchanged.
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
        """Use the assembled base key, including the original game's AREA keys."""
        return _missing_text(level.dialog_key)

    @overload
    def level_name(self, level: Level, *, fallback: Literal[True]) -> str: ...

    @overload
    def level_name(self, level: Level, *, fallback: bool = False) -> str | None: ...

    def level_name(self, level: Level, *, fallback: bool = False) -> str | None:
        """Look up the chapter name, optionally using Everest's missing Dialog marker."""
        name = self.get(level.dialog_key)
        return self.level_fallback(level) if name is None and fallback else name

    def _campaign_names(self, keys: Sequence[str]) -> Translations:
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

    @staticmethod
    def collab_fallback(collab_id: str) -> str:
        """Use the untranslated LevelSet name of the canonical Collab lobby."""
        return _campaign_fallback(dialog_keys.collab_campaign_key(collab_id))

    @overload
    def collab_name(self, collab_id: str, *, fallback: Literal[True]) -> str: ...

    @overload
    def collab_name(self, collab_id: str, *, fallback: bool = False) -> str | None: ...

    def collab_name(self, collab_id: str, *, fallback: bool = False) -> str | None:
        """Look up the Collab name with the same priority and fallback as its lobby."""
        base_key = dialog_keys.collab_campaign_key(collab_id)
        name = self._campaign_name(dialog_keys.campaign_keys(base_key))
        return self.collab_fallback(collab_id) if name is None and fallback else name

    def campaign_names(self, campaign: Campaign) -> Translations:
        """Return written LevelSet names by language, without language fallback."""
        return self._campaign_names(campaign.dialog_keys)

    @staticmethod
    def campaign_fallback(campaign: Campaign) -> str:
        """Return the campaign name Everest uses when its translations are missing."""
        return _campaign_fallback(campaign.dialog_key)

    @overload
    def campaign_name(self, campaign: Campaign, *, fallback: Literal[True]) -> str: ...

    @overload
    def campaign_name(self, campaign: Campaign, *, fallback: bool = False) -> str | None: ...

    def campaign_name(self, campaign: Campaign, *, fallback: bool = False) -> str | None:
        """Look up a campaign name, optionally using Everest's LevelSet fallback.

        Look up each candidate in the selected language and English before trying
        the next candidate. An empty translation counts as a match.
        """
        name = self._campaign_name(campaign.dialog_keys)
        return self.campaign_fallback(campaign) if name is None and fallback else name

    def _campaign_name(self, keys: Iterable[str]) -> str | None:
        for key in keys:
            if (name := self.get(key)) is not None:
                return name
        return None
