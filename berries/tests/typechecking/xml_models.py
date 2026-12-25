"""Frozen XML snapshots and editable save models share one model base."""

# pyright: reportUnnecessaryTypeIgnoreComment=error

lazy from collections.abc import Hashable

lazy from berries.game.saves.codecs.xml.fields import MapFields
lazy from berries.game.saves.progress.map_ref import MapRef
lazy from berries.game.saves.progress.session_state import PlayerInventory


def check_map_key(ref: MapRef) -> Hashable:
    ref.level_id = 1  # pyright: ignore[reportAttributeAccessIssue]
    return ref


def check_field_mutability(fields: MapFields, inventory: PlayerInventory) -> None:
    fields.completed = True  # pyright: ignore[reportAttributeAccessIssue]
    fields.deaths = 1  # pyright: ignore[reportAttributeAccessIssue]
    inventory.dashes = 1
