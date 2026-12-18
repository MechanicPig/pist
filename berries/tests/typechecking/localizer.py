"""Raw Dialog definitions and case-insensitive lookup have different input contracts."""

# pyright: reportUnnecessaryTypeIgnoreComment=error

from collex import CaseFoldDict, FrozenCaseFoldDict

from berries.game import dialog
from berries.game.localizer import Localizer


def check_dialog_inputs() -> None:
    definitions = {'en': {'TITLE': 'Title'}}
    Localizer(dialog.Catalog.from_raw(definitions))
    Localizer(dialog.merge([definitions]))
    Localizer(
        {'en': CaseFoldDict({'TITLE': 'Title'}), 'fr': FrozenCaseFoldDict({'TITLE': 'Titre'})}
    )
    Localizer(definitions)  # pyright: ignore[reportArgumentType]
