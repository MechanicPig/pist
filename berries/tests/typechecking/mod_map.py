"""A map always exposes its physical source. Only the catalog resolves snapshots."""

from typing import assert_type

from berries.game.campaigns import CampaignCatalog
from berries.game.maps import Map, ModMap
from berries.game.mod_scan import ScannedMod
from berries.game.mods import LocalMod


def check_map(asset: Map, catalog: CampaignCatalog) -> None:
    assert_type(catalog.mod_for(asset), ScannedMod | None)
    if isinstance(asset, ModMap):
        assert_type(asset.mod, LocalMod)
        assert_type(next(asset.mod.iter_maps()), ModMap)
        assert_type(catalog.loaded_mods[asset.mod], ScannedMod)
