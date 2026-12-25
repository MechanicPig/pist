"""Shared transport fields for the bundled map previews."""

lazy from typing import Self

from pydantic import BaseModel, Field

lazy from berries import map_layout
lazy from berries.game.map_data import AttrValue


class PreviewEntityResp(BaseModel, frozen=True, extra='forbid'):
    x: int | float
    y: int | float
    kind: str
    key: str | None = None
    sprite: str | None = None
    entity_id: str | None = Field(default=None, serialization_alias='entityId')
    attrs: dict[str, AttrValue] | None = None

    @classmethod
    def from_entity(cls, entity: map_layout.MapPreviewEntity) -> Self:
        return cls(
            x=entity.x,
            y=entity.y,
            kind=entity.kind,
            key=entity.key,
            sprite=entity.sprite,
            entity_id=entity.entity_name,
            attrs=None if entity.attrs is None else dict(entity.attrs),
        )


class PreviewRoomResp[E: PreviewEntityResp](BaseModel, frozen=True, extra='forbid'):
    name: str
    x: int | None
    y: int | None
    width: int | None
    height: int | None
    background: tuple[str, ...]
    solids: tuple[str, ...]
    entities: tuple[E, ...]
    respawns: tuple[map_layout.MapRespawn, ...]
