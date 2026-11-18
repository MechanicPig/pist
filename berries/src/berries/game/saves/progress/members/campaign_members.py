"""Partition-owned Campaign collections."""

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from copy import deepcopy
from operator import attrgetter
from typing import TYPE_CHECKING, Self, overload
from weakref import WeakSet

from typing_extensions import Sentinel as sentinel

from berries.containers import IdentityDict, KeyedOrderedDict
from berries.game.saves.errors import BadProgressSave
from berries.game.saves.partition import ProgressPartition

from ._level_index_state import LevelIndexState

if TYPE_CHECKING:
    from berries.game.saves.progress.campaign import CampaignProgress

type _Member = CampaignProgress

_MISSING = sentinel('_MISSING')
_MEMBER_KEY: Callable[[_Member], str] = attrgetter('name')


class CampaignMembers(Mapping[str, _Member]):
    """One Mod partition's campaign names and coordinated member registration."""

    @overload
    def __init__(
        self, values: CampaignMembers, *, partition: ProgressPartition | None = None
    ) -> None: ...

    @overload
    def __init__(
        self,
        values: Iterable[_Member] = (),
        *,
        partition: ProgressPartition = ProgressPartition.MODS,
    ) -> None: ...

    def __init__(
        self,
        values: Iterable[_Member] | CampaignMembers = (),
        *,
        partition: ProgressPartition | None = None,
    ) -> None:
        self._states: WeakSet[LevelIndexState] = WeakSet()
        if isinstance(values, CampaignMembers):
            self._partition = values.partition if partition is None else partition
            self._data = values._data.copy()  # noqa: SLF001
            if self._partition is not values.partition:
                self.validate_ownership()
        else:
            self._partition = ProgressPartition.MODS if partition is None else partition
            self._data = KeyedOrderedDict(values, key=_MEMBER_KEY)
            self.validate_ownership()

    @classmethod
    def _from_decoded(
        cls,
        values: Iterable[_Member],
        *,
        partition: ProgressPartition = ProgressPartition.MODS,
    ) -> Self:
        """Assemble decoder input after identities and conflicts were checked."""
        result = cls(partition=partition)
        result._data.update(values)
        return result

    def validate_member(self, value: _Member) -> None:
        """Reject an active vanilla placeholder and invalid Level ownership."""
        if value.name == 'Celeste' and self._partition is not ProgressPartition.RECYCLED:
            raise BadProgressSave('Celeste progress belongs to MainSave.vanilla.')
        value.levels.validate_ownership()

    def validate_ownership(self) -> None:
        """Validate this partition without requiring another partition's repair."""
        for value in self.values():
            self.validate_member(value)

    @property
    def partition(self) -> ProgressPartition:
        return self._partition

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __getitem__(self, name: str) -> _Member:
        return self._data[name]

    def __contains__(self, name: object) -> bool:
        return name in self._data

    def __eq__(self, other: object) -> bool:
        if isinstance(other, CampaignMembers):
            return self.partition is other.partition and self._data == other._data
        return super().__eq__(other)

    def _install_single(self, value: _Member) -> None:
        updates = [(state, state.prepare_campaign_add((value,))) for state in self._states]
        self._data.add(value)
        for state, delta in updates:
            state.install_delta(delta)

    def _uninstall(self, names: Collection[str]) -> None:
        updates = [(state, state.prepare_campaign_removal(names)) for state in self._states]
        for name in names:
            del self._data[name]
        for state, delta in updates:
            state.install_delta(delta)

    @staticmethod
    def update_together(*changes: tuple[CampaignMembers, _Member]) -> None:
        """Preflight all memberships and related indexes before any installation."""
        groups: IdentityDict[CampaignMembers, dict[str, _Member]] = IdentityDict()
        for members, campaign in changes:
            members.validate_member(campaign)
            groups.setdefault(members, {})[campaign.name] = campaign

        updates = [
            (state, state.prepare_campaign_add(values.values()))
            for members, values in groups.items()
            for state in members._states  # noqa: SLF001
        ]

        for members, values in groups.items():
            members._data.update(values.values())  # noqa: SLF001

        for state, delta in updates:
            state.install_delta(delta)

    def add(self, value: _Member, /) -> None:
        self.validate_member(value)
        if self._states:
            self._install_single(value)
        else:
            self._data.add(value)

    def adddefault(self, value: _Member, /) -> _Member:
        if (old := self.get(value.name)) is not None:
            return old
        self.add(value)
        return value

    def replace(self, value: _Member, /) -> None:
        if value.name not in self:
            raise KeyError(value.name)
        self.add(value)

    def update(self, other: Iterable[_Member] | CampaignMembers) -> None:
        """Apply inputs in order, retaining successful writes if a later one fails."""
        if other is self:
            self.validate_ownership()
            return

        for campaign in other.values() if isinstance(other, CampaignMembers) else other:
            self.add(campaign)

    def __delitem__(self, name: str) -> None:
        if not self._states:
            del self._data[name]
            return
        if name not in self:
            raise KeyError(name)
        self._uninstall((name,))

    @overload
    def pop(self, name: str, /) -> _Member: ...

    @overload
    def pop[T](self, name: str, /, default: T) -> _Member | T: ...

    def pop[T](self, name: str, /, default: T | _MISSING = _MISSING) -> _Member | T:
        if not self._states:
            return self._data.pop(name) if default is _MISSING else self._data.pop(name, default)
        if name not in self:
            if default is _MISSING:
                raise KeyError(name)
            return default
        value = self[name]
        del self[name]
        return value

    def popitem(self, last: bool = True) -> tuple[str, _Member]:
        """Remove the last member, or the first if last is false."""
        if not self._states:
            return self._data.popitem(last)
        if not self:
            raise KeyError('popitem from empty progress members')
        name = next(reversed(self._data) if last else iter(self._data))
        return name, self.pop(name)

    def clear(self) -> None:
        if self._states:
            self._uninstall(tuple(self))
        else:
            self._data.clear()

    def __copy__(self) -> Self:
        return type(self)(self)

    def copy(self) -> Self:
        return self.__copy__()

    def __deepcopy__(self, memo: dict[int, object]) -> Self:
        result = type(self)(partition=self._partition)
        memo[id(self)] = result
        result._data = deepcopy(self._data, memo)  # noqa: SLF001
        return result
