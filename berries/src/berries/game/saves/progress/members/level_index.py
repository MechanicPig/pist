"""Live SID views over save progress."""

from collections.abc import Mapping
from contextlib import contextmanager
from typing import overload
lazy from collections.abc import Generator, Iterable, Iterator
lazy from typing import Self

from berries.game.saves.progress.level import LevelProgress, campaign_name
lazy from berries.game.saves.progress.views import VanillaProgressView

from ._level_index_state import CombinedLevelIndexState, LevelIndexState
lazy from .campaign_members import CampaignMembers

_MISSING = sentinel('_MISSING')


class LevelIndex(Mapping[str, LevelProgress]):
    """A live SID view obtained from a save root."""

    def __init__(
        self, campaigns: CampaignMembers, *, vanilla: VanillaProgressView | None = None
    ) -> None:
        """Index one Mod partition, optionally checking conflicts with vanilla levels."""
        self._state = (
            LevelIndexState(campaigns)
            if vanilla is None
            else CombinedLevelIndexState(campaigns, vanilla)
        )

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
        self.pop(sid)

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

    def __init__(self, campaigns: CampaignMembers, vanilla: VanillaProgressView) -> None:
        self._vanilla = vanilla
        self._mods = LevelIndex(campaigns, vanilla=vanilla)
        # Both views must observe the same registrations, including after a root rebind.
        self._state = self._mods._state  # noqa: SLF001

    @property
    def mods(self) -> LevelIndex:
        """The stable Mod-only view sharing this index's SID checks and insertion order."""
        return self._mods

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


@contextmanager
def replacing_campaigns(*changes: tuple[LevelIndex, CampaignMembers]) -> Generator[None]:
    """Preflight every partition before the root swaps its campaign bindings."""
    for _, campaigns in changes:
        campaigns.validate_ownership()
    bindings = ((view._state, campaigns) for view, campaigns in changes)  # noqa: SLF001
    prepared = [(state, campaigns, state.prepare(campaigns)) for state, campaigns in bindings]
    yield
    for state, campaigns, index in prepared:
        state.install(campaigns, index)
