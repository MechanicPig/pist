"""Live SID views over save progress."""

from collections.abc import Iterable, Iterator, Mapping
from typing import Self, overload

from typing_extensions import Sentinel as sentinel

from berries.game.saves.progress.level import LevelProgress, campaign_name

from ._level_index_state import CampaignOwner, LevelIndexState

_MISSING = sentinel('_MISSING')


class LevelIndex(Mapping[str, LevelProgress]):
    """A live SID view obtained from a save root."""

    def __init__(self, state: LevelIndexState) -> None:
        self._state = state

    def __len__(self) -> int:
        return len(self._state.data)

    def __iter__(self) -> Iterator[str]:
        return iter(self._state.data)

    def __contains__(self, sid: object, /) -> bool:
        return sid in self._state.data

    def __getitem__(self, sid: str, /) -> LevelProgress:
        return self._state.data[sid][sid]

    def add(self, value: LevelProgress, /) -> None:
        self._state.campaigns[campaign_name(value.sid)].levels.add(value)

    def adddefault(self, value: LevelProgress, /) -> LevelProgress:
        if (old := self.get(value.sid)) is not None:
            return old
        self.add(value)
        return value

    def replace(self, value: LevelProgress, /) -> None:
        if value.sid not in self:
            raise KeyError(value.sid)
        self.add(value)

    def update(self, other: Iterable[LevelProgress] | LevelIndex) -> None:
        """Apply inputs in order, retaining successful writes if a later one fails."""
        if other is self:
            self._validate_ownership()
            return

        for value in other.values() if isinstance(other, LevelIndex) else other:
            self.add(value)

    def _validate_ownership(self) -> None:
        self._state.campaigns.validate_ownership()

    def __delitem__(self, sid: str, /) -> None:
        self.pop(sid)  # pyright: ignore[reportUnusedCallResult]

    @overload
    def pop(self, sid: str, /) -> LevelProgress: ...

    @overload
    def pop[T](self, sid: str, /, default: T) -> LevelProgress | T: ...

    def pop[T](self, sid: str, /, default: T | _MISSING = _MISSING) -> LevelProgress | T:
        if (value := self._pop(sid)) is not None:
            return value
        if default is _MISSING:
            raise KeyError(sid)
        return default

    def _pop(self, sid: str) -> LevelProgress | None:
        if (owner := self._state.data.get(sid)) is not None:
            return owner.pop(sid)
        return None

    def popitem(self) -> tuple[str, LevelProgress]:
        if not self._state.data:
            raise KeyError('popitem from empty view')
        sid = next(reversed(self._state.data))
        return sid, self._state.data[sid].pop(sid)

    def clear(self) -> None:
        for campaign in self._state.campaigns.values():
            campaign.levels.clear()

    def __deepcopy__(self, memo: dict[int, object]) -> Self:
        raise TypeError('Deep-copy the underlying data instead of the view.')


class CombinedLevelIndex(LevelIndex):
    """Present vanilla levels before the active Mod index."""

    def __init__(self, state: LevelIndexState) -> None:
        super().__init__(state)
        vanilla = state.vanilla
        if vanilla is None:
            raise ValueError('Combined level index requires a vanilla binding.')
        self._vanilla: CampaignOwner = vanilla

    def __len__(self) -> int:
        return len(self._vanilla.levels) + super().__len__()

    def __iter__(self) -> Iterator[str]:
        yield from self._vanilla.levels
        yield from super().__iter__()

    def __contains__(self, sid: object, /) -> bool:
        return super().__contains__(sid) or sid in self._vanilla.levels

    def __getitem__(self, sid: str, /) -> LevelProgress:
        if (level := self._vanilla.levels.get(sid)) is not None:
            return level
        return super().__getitem__(sid)

    def add(self, value: LevelProgress, /) -> None:
        if campaign_name(value.sid) == self._vanilla.name:
            self._vanilla.levels.add(value)
        else:
            super().add(value)

    def _validate_ownership(self) -> None:
        self._vanilla.levels.validate_ownership()
        super()._validate_ownership()

    def _pop(self, sid: str) -> LevelProgress | None:
        if (value := self._vanilla.levels.pop(sid, None)) is not None:
            return value
        return super()._pop(sid)

    def popitem(self) -> tuple[str, LevelProgress]:
        if not self._state.data and self._vanilla.levels:
            return self._vanilla.levels.popitem()
        return super().popitem()

    def clear(self) -> None:
        self._vanilla.levels.clear()
        super().clear()
