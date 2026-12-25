"""A map always exposes its physical source. Only the catalog resolves snapshots."""

from typing import assert_type

from berries.game.maps import ModMap
from berries.game.mods import LocalMod, ModReader
from berries.game.mods.inventory import ModInfo, Provider
from berries.game.mods.scanner import ModSnapshot
lazy from berries.game.campaigns import CampaignCatalog
lazy from berries.game.maps import Map
lazy from berries.game.mods import ModScanner


def check_scanner(scanner: ModScanner, mod: LocalMod) -> None:
    assert_type(scanner.read_mod_info(mod.path), ModInfo | None)
    assert_type(scanner.read_mod_snapshot(mod.path), ModSnapshot | None)
    assert_type(scanner.scan_manifests().enabled_mods, list[ModInfo])
    assert_type(scanner.scan().enabled_mods, list[ModSnapshot])


def check_map(asset: Map, catalog: CampaignCatalog) -> None:
    assert_type(catalog.mod_for(asset), ModSnapshot | None)
    if isinstance(asset, ModMap):
        assert_type(asset.mod, LocalMod)
        with asset.mod.open() as reader:
            assert_type(reader, ModReader)
            assert_type(next(reader.iter_maps()), ModMap)
        snapshot = assert_type(catalog.loaded_mods[asset.mod], ModSnapshot)
        provider = assert_type(next(snapshot.iter_providers()), Provider[ModSnapshot])
        assert_type(provider.mod, ModSnapshot)
