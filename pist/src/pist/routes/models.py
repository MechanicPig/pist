"""User-confirmed routes through concrete map files."""

lazy from collections.abc import Set as AbstractSet
lazy from typing import Self

from pydantic import BaseModel, Field, model_validator
lazy from pydantic import PositiveInt


class MapRoute(BaseModel, frozen=True, extra='forbid'):
    """The user-confirmed main rooms for one concrete map file."""

    map_file: str
    rooms: tuple[str, ...]
    room_counts: dict[str, PositiveInt] = Field(default_factory=dict)
    excluded_entities: frozenset[str] = Field(default_factory=frozenset)

    @model_validator(mode='after')
    def validate_rooms(self) -> MapRoute:
        if len(set(self.rooms)) != len(self.rooms):
            raise ValueError('Map route must not contain duplicate rooms.')
        if not self.room_counts.keys() <= set(self.rooms):
            raise ValueError('Map route room counts must refer to selected rooms.')
        return self

    def for_rooms(self, available: AbstractSet[str]) -> Self:
        """Project confirmed room weights onto this map version without rewriting the route."""
        if all(room in available for room in self.rooms):
            return self
        return self.model_copy(
            update={
                'rooms': tuple(name for name in self.rooms if name in available),
                'room_counts': {
                    name: n for name, n in self.room_counts.items() if name in available
                },
            }
        )

    @property
    def room_count(self) -> int:
        """Return the weighted number of user-confirmed main rooms."""
        return sum(self.room_counts.get(room, 1) for room in self.rooms)
