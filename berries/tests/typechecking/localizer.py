"""Raw Dialog definitions and case-insensitive lookup have different input contracts."""

# pyright: reportUnnecessaryTypeIgnoreComment=error

from typing import assert_type

from collex import CaseFoldDict, CaseFoldMapping, FrozenCaseFoldDict

from berries.game import dialog
from berries.game.localizer import Localizer
lazy from berries.game.campaigns import Campaign
lazy from berries.game.levels import Level


def check_dialog_inputs() -> None:
    definitions = {'en': {'TITLE': 'Title'}}
    Localizer(dialog.Catalog.from_raw(definitions))
    Localizer(dialog.merge([definitions]))
    Localizer(
        {'en': CaseFoldDict({'TITLE': 'Title'}), 'fr': FrozenCaseFoldDict({'TITLE': 'Titre'})}
    )
    Localizer(definitions)  # pyright: ignore[reportArgumentType]


def check_read_only_inputs(entries: CaseFoldMapping[str], data: dialog.Dialog) -> None:
    localizer = Localizer({'en': entries})
    assert_type(localizer.dialogs['en'], CaseFoldMapping[str])
    assert_type(dialog.resolve('{+TITLE}', entries), str)
    dialog.rename_many(data, entries)
    dialog.resolve_all(entries)  # pyright: ignore[reportArgumentType]
    dialog.rename_many(entries, data)  # pyright: ignore[reportArgumentType]
    dialog.resolve('{+TITLE}', {'TITLE': 'Title'})  # pyright: ignore[reportArgumentType]
    dialog.rename_many(data, {'TITLE': 'Name'})  # pyright: ignore[reportArgumentType]


def check_name_fallback(localizer: Localizer, level: Level, campaign: Campaign, flag: bool) -> None:
    assert_type(localizer.level_name(level), str | None)
    assert_type(localizer.campaign_name(campaign), str | None)
    assert_type(localizer.collab_name('Pack'), str | None)
    assert_type(localizer.level_name(level, fallback=True), str)
    assert_type(localizer.campaign_name(campaign, fallback=True), str)
    assert_type(localizer.collab_name('Pack', fallback=True), str)
    assert_type(localizer.level_name(level, fallback=flag), str | None)
    assert_type(localizer.campaign_name(campaign, fallback=flag), str | None)
    assert_type(localizer.collab_name('Pack', fallback=flag), str | None)
