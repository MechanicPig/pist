"""Campaign-owned chapter collections."""

import operator as op
from collections.abc import Mapping
from contextlib import contextmanager
from copy import deepcopy
from typing import overload
from weakref import WeakSet
lazy from collections.abc import Callable, Collection, Generator, Iterable, Iterator
lazy from typing import Self

from collex import KeyedOrderedDict

from berries.game.saves.errors import BadProgressSave
from berries.game.saves.progress.level import LevelProgress, campaign_name
from berries.game.vanilla import VANILLA_SIDS
lazy from berries.game.saves.progress.views import AnyCampaignProgress

lazy from ._level_index_state import IndexDelta, LevelIndexState

type _Member = LevelProgress

_MISSING = sentinel('_MISSING')
_MEMBER_KEY: Callable[[_Member], str] = op.attrgetter('sid')


class LevelMembers(Mapping[str, _Member]):
    """SID-keyed levels; new writes must belong to the enclosing campaign."""

    @overload
    def __init__(self, values: LevelMembers, *, name: str | None = None) -> None: ...

    @overload
    def __init__(self, values: Iterable[_Member] = (), *, name: str) -> None: ...

    def __init__(
        self, values: Iterable[_Member] | LevelMembers = (), *, name: str | None = None
    ) -> None:
        self._states: WeakSet[LevelIndexState] = WeakSet()
        if isinstance(values, LevelMembers):
            self._name = values.name if name is None else name
            self._data = values._data.copy()  # noqa: SLF001
            if self._name != values.name:
                self.validate_ownership()
        else:
            if name is None:
                raise TypeError('name is required when constructing LevelMembers from an iterable')
            self._name = name
            self._data = KeyedOrderedDict(values, key=_MEMBER_KEY)
            self.validate_ownership()

    @classmethod
    def vanilla(cls) -> Self:
        return cls((LevelProgress(sid, id=i) for i, sid in enumerate(VANILLA_SIDS)), name='Celeste')

    @classmethod
    def _from_decoded(cls, name: str, values: Iterable[_Member]) -> Self:
        """Assemble checked decoder input, retaining lenient ownership errors.

        This is not a structural replacement: new installations must validate
        ownership again before attaching the decoded members to an existing root.
        """
        result = cls(name=name)
        result._data.update(values)
        return result

    def validate_member(self, value: _Member) -> None:
        """Require a newly installed SID to belong to this campaign."""
        if campaign_name(value.sid) != self.name:
            raise BadProgressSave(f'SID {value.sid!r} does not belong to {self.name!r}.')

    def validate_ownership(self) -> None:
        """Check all retained members before a structural installation or write."""
        for value in self.values():
            self.validate_member(value)

    @property
    def name(self) -> str:
        return self._name

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __getitem__(self, sid: str) -> _Member:
        return self._data[sid]

    def __contains__(self, sid: object) -> bool:
        return sid in self._data

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LevelMembers):
            return self.name == other.name and self._data == other._data
        return super().__eq__(other)

    def _install_single(self, value: _Member) -> None:
        sid = value.sid
        updates = [(state, state.prepare_level_add(self, sid)) for state in self._states]
        self._data.add(value)
        for state, delta in updates:
            state.install_delta(delta)

    def _uninstall(self, names: Collection[str]) -> None:
        updates = [(state, state.prepare_level_removal(self, names)) for state in self._states]
        for sid in names:
            del self._data[sid]
        for state, delta in updates:
            state.install_delta(delta)

    def add(self, value: _Member, /) -> None:
        self.validate_member(value)
        if self._states:
            self._install_single(value)
        else:
            self._data.add(value)

    def adddefault(self, value: _Member, /) -> _Member:
        if (old := self.get(value.sid)) is not None:
            return old
        self.add(value)
        return value

    def replace(self, value: _Member, /) -> None:
        if value.sid not in self:
            raise KeyError(value.sid)
        self.add(value)

    def update(self, other: Iterable[_Member] | LevelMembers) -> None:
        """Apply inputs in order, retaining successful writes if a later one fails."""
        if other is self:
            self.validate_ownership()
            return

        for level in other.values() if isinstance(other, LevelMembers) else other:
            self.add(level)

    def __delitem__(self, sid: str) -> None:
        if not self._states:
            del self._data[sid]
            return
        if sid not in self:
            raise KeyError(sid)
        self._uninstall((sid,))

    @overload
    def pop(self, sid: str, /) -> _Member: ...

    @overload
    def pop[T](self, sid: str, /, default: T) -> _Member | T: ...

    def pop[T](self, sid: str, /, default: T | _MISSING = _MISSING) -> _Member | T:
        if not self._states:
            return self._data.pop(sid) if default is _MISSING else self._data.pop(sid, default)
        if sid not in self:
            if default is _MISSING:
                raise KeyError(sid)
            return default
        value = self[sid]
        del self[sid]
        return value

    def popitem(self, last: bool = True) -> tuple[str, _Member]:
        """Remove the last member, or the first if last is false."""
        if not self._states:
            return self._data.popitem(last)
        if not self:
            raise KeyError('popitem from empty progress members')
        sid = next(reversed(self._data) if last else iter(self._data))
        return sid, self.pop(sid)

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
        result = type(self)(name=self.name)
        memo[id(self)] = result
        result._data = deepcopy(self._data, memo)  # noqa: SLF001
        return result


@contextmanager
def replacing_levels(*changes: tuple[AnyCampaignProgress, LevelMembers]) -> Generator[None]:
    """Check all owners and indexes before rebinding any campaign's levels."""
    updates: list[tuple[LevelIndexState, IndexDelta]] = []
    for owner, replacement in changes:
        if replacement.name != owner.name:
            raise ValueError(f'Level members must belong to {owner.name!r}.')
        replacement.validate_ownership()
        for state in owner.levels._states:  # noqa: SLF001
            updates.append((state, state.prepare_rebind(owner, replacement)))
    yield
    for state, delta in updates:
        state.install_delta(delta)
