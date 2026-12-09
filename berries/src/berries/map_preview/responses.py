"""Shared transport fields for the bundled map previews."""

from pydantic import Field

from berries import map_layout
from berries.game.map_data import AttrValue
from berries.models import FrozenModel


class PreviewEntityResp(FrozenModel):
    x: int | float
    y: int | float
    kind: str
    key: str | None = None
    sprite: str | None = None
    entity_id: str | None = Field(default=None, serialization_alias='entityId')
    attrs: dict[str, AttrValue] | None = None


class PreviewRoomResp[E: PreviewEntityResp](FrozenModel):
    name: str
    x: int | None
    y: int | None
    width: int | None
    height: int | None
    background: tuple[str, ...]
    solids: tuple[str, ...]
    entities: tuple[E, ...]
    respawns: tuple[map_layout.MapRespawn, ...]
