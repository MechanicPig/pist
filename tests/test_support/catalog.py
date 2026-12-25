"""Exercise the public catalog loader with isolated, pre-read content facts."""

from pathlib import Path
lazy from collections.abc import Iterable

from pytest import MonkeyPatch

from berries.game import vanilla
from berries.game.campaigns import CampaignCatalog
from berries.game.mods.scanner import ModScanReport
lazy from berries.game.dialog.types import DialogDefinitions
lazy from berries.game.map_hiders import MapHiderRules
lazy from berries.game.maps import Map
lazy from berries.game.mods.scanner import ModSnapshot


def make_catalog(
    mods: Iterable[ModSnapshot],
    *,
    vanilla_maps: Iterable[Map] = (),
    base: DialogDefinitions | None = None,
    map_hider_rules: MapHiderRules | None = None,
) -> CampaignCatalog:
    """Bypass physical scanning, not the public loading or assembly workflow."""
    game_dir = Path('SyntheticCeleste')
    report = ModScanReport(mods_dir=str(game_dir / 'Mods'), disabled_filenames=(), mods=tuple(mods))
    maps = tuple(vanilla_maps)
    with MonkeyPatch.context() as patch:
        patch.setattr(vanilla, 'load_maps', lambda _: maps)
        patch.setattr(vanilla, 'load_dialogs', lambda *args, **kwargs: base or {})
        return CampaignCatalog.from_game_dir(
            game_dir, scan_report=report, map_hider_rules=map_hider_rules
        )
