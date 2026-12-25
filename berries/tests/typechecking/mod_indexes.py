"""Mod indexes expose their concrete immutable mapping types."""

from typing import assert_type

from berries.game.mods.inventory import ModInfo, Provider
from berries.game.mods.management import DepStatus
lazy from berries.game.mods.management import ModManager


def check_indexes(manager: ModManager) -> None:
    assert_type(manager.graph.mods, frozendict[str, ModInfo])
    assert_type(manager.graph.by_name, frozendict[str, tuple[Provider, ...]])
    assert_type(manager.mods, frozendict[str, ModInfo])
    view = manager.inspect()
    assert_type(view.duplicates, frozendict[str, tuple[Provider, ...]])
    assert_type(view.missing, frozendict[str, tuple[DepStatus, ...]])
