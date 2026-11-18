from collections import OrderedDict
from collections.abc import (
    Callable,
    ItemsView,
    Iterable,
    Iterator,
    KeysView,
    Mapping,
    MutableMapping,
    ValuesView,
)
from collections.abc import Set as AbstractSet
from itertools import repeat
from reprlib import recursive_repr
from typing import TYPE_CHECKING, Any, Protocol, Self, cast, overload

from typing_extensions import Sentinel as sentinel

if TYPE_CHECKING:
    from _typeshed import SupportsKeysAndGetItem
else:
    from collections.abc import Mapping as SupportsKeysAndGetItem

_MISSING = sentinel('_MISSING')

type _Item[T] = tuple[str, T]
type _UpdateSource[T] = SupportsKeysAndGetItem[str, T] | Iterable[_Item[T]]


class IdentityDict[KT, VT](MutableMapping[KT, VT]):
    """Map object identities to values, retaining keys even if they are unhashable."""

    def __init__(self, other: Mapping[KT, VT] | Iterable[tuple[KT, VT]] = (), /) -> None:
        self._data: dict[int, tuple[KT, VT]] = {}
        self.update(other)

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[KT]:
        for key, _ in self._data.values():
            yield key

    def __reversed__(self) -> Iterator[KT]:
        for key, _ in reversed(self._data.values()):
            yield key

    def __contains__(self, key: object, /) -> bool:
        return id(key) in self._data

    def __getitem__(self, key: KT, /) -> VT:
        try:
            return self._data[id(key)][1]
        except KeyError:
            raise KeyError(key) from None

    def __setitem__(self, key: KT, value: VT, /) -> None:
        self._data[id(key)] = key, value

    def __delitem__(self, key: KT, /) -> None:
        try:
            del self._data[id(key)]
        except KeyError:
            raise KeyError(key) from None

    def setdefault[T](self: IdentityDict[KT, T], key: KT, default: T = None, /) -> T:
        return self._data.setdefault(id(key), (key, default))[1]

    @overload
    def update(self, other: SupportsKeysAndGetItem[KT, VT], /) -> None: ...

    @overload
    def update(self, other: Iterable[tuple[KT, VT]], /) -> None: ...

    @overload
    def update(
        self: IdentityDict[str, VT],
        other: SupportsKeysAndGetItem[str, VT] | Iterable[tuple[str, VT]] = (),
        /,
        **kwargs: VT,
    ) -> None: ...

    def update(
        self,
        other: SupportsKeysAndGetItem[Any, VT] | Iterable[tuple[Any, VT]] = (),
        /,
        **kwargs: VT,
    ) -> None:
        if isinstance(other, IdentityDict) and type(self).__setitem__ is IdentityDict.__setitem__:
            original = cast(IdentityDict[KT, VT], other)
            self._data.update(original._data)  # noqa: SLF001
        else:
            super().update(other)
        for key, value in kwargs.items():
            self[cast(KT, key)] = value

    def __eq__(self, other: object, /) -> bool:
        if isinstance(other, IdentityDict):
            return self._data == other._data
        return NotImplemented

    @recursive_repr()
    def __repr__(self) -> str:
        return f'{type(self).__name__}({list(self._data.values())!r})'


class KeyedDict[KT, VT](Mapping[KT, VT]):
    """Ordered mapping whose keys are derived from values by a fixed instance rule.

    Adding overwrites an existing value without changing its position.
    Values must retain the same derived key while stored.
    """

    @overload
    def __init__(self, values: KeyedDict[Any, VT], *, key: Callable[[VT], KT]) -> None: ...

    @overload
    def __init__(self, values: Iterable[VT] = (), *, key: Callable[[VT], KT]) -> None: ...

    def __init__(
        self, values: Iterable[VT] | KeyedDict[Any, VT] = (), *, key: Callable[[VT], KT]
    ) -> None:
        self._key = key
        self._data = self._new_data()
        self.update(values)

    def _new_data(self) -> dict[KT, VT]:
        return {}

    @property
    def key(self) -> Callable[[VT], KT]:
        return self._key

    def __len__(self) -> int:
        return len(self._data)

    def __contains__(self, key: object, /) -> bool:
        return key in self._data

    def __iter__(self) -> Iterator[KT]:
        return iter(self._data)

    def __reversed__(self) -> Iterator[KT]:
        return reversed(self._data)

    def keys(self) -> KeysView[KT]:
        return self._data.keys()

    def values(self) -> ValuesView[VT]:
        return self._data.values()

    def items(self) -> ItemsView[KT, VT]:
        return self._data.items()

    def __getitem__(self, key: KT, /) -> VT:
        return self._data[key]

    @overload
    def get(self, key: KT, /) -> VT | None: ...

    @overload
    def get(self, key: KT, /, default: VT) -> VT: ...

    @overload
    def get[T](self, key: KT, /, default: T) -> VT | T: ...

    def get[T](self, key: KT, /, default: T = None) -> VT | T:
        return self._data.get(key, default)

    def __eq__(self, other: object, /) -> bool:
        if isinstance(other, KeyedDict):
            # Compare native storage without allocating temporary mappings.
            return self._data == other._data
        if isinstance(other, dict):
            return self._data == other
        if isinstance(other, Mapping):
            return self._data == dict(other.items())
        return NotImplemented

    def __delitem__(self, key: KT, /) -> None:
        del self._data[key]

    def add(self, value: VT, /) -> None:
        self._data[self._key(value)] = value

    def adddefault(self, value: VT, /) -> VT:
        return self._data.setdefault(self._key(value), value)

    def update(self, other: Iterable[VT] | KeyedDict[Any, VT]) -> None:
        if other is self:
            return
        if isinstance(other, KeyedDict):
            # Mapping also satisfies Iterable (of keys); treat maps as value inputs.
            mapped = cast(KeyedDict[Any, VT], other)
            if not mapped:
                return
            # Bulk copying must not bypass a subclass's public insertion constraints.
            if mapped.key is self._key and type(self).add is KeyedDict.add:
                # An identical projection lets both storage types reuse existing keys.
                compatible = cast(KeyedDict[KT, VT], mapped)
                self._data.update(compatible._data)  # noqa: SLF001
                return
            values = mapped.values()
        else:
            values = other
        for value in values:
            self.add(value)

    def replace(self, value: VT, /) -> None:
        key = self._key(value)
        if key not in self._data:
            raise KeyError(key)
        self._data[key] = value

    @overload
    def pop(self, key: KT, /) -> VT: ...

    @overload
    def pop[T](self, key: KT, /, default: T) -> VT | T: ...

    def pop[T](self, key: KT, /, default: T | _MISSING = _MISSING) -> VT | T:
        if default is _MISSING:
            return self._data.pop(key)
        return self._data.pop(key, default)

    def popitem(self) -> tuple[KT, VT]:
        return self._data.popitem()

    def clear(self) -> None:
        self._data.clear()

    def copy(self) -> Self:
        return self.__copy__()

    def __copy__(self) -> Self:
        return type(self)(self, key=self._key)

    @recursive_repr()
    def __repr__(self) -> str:
        return f'{type(self).__name__}({list(self._data.values())!r}, key={self._key!r})'


class KeyedOrderedDict[KT, VT](KeyedDict[KT, VT]):
    """Derived-key mapping with order-sensitive equality against ordered mappings."""

    _data: OrderedDict[KT, VT]

    def _new_data(self) -> OrderedDict[KT, VT]:
        return OrderedDict()

    def popitem(self, last: bool = True) -> tuple[KT, VT]:
        return self._data.popitem(last)

    def move_to_end(self, key: KT, /, last: bool = True) -> None:
        self._data.move_to_end(key, last)


class _CaseFoldable[T](Protocol):
    def casefold(self) -> T: ...


class FrozenCaseFoldSet(AbstractSet[str]):
    """An immutable string set with Unicode case-folded membership checks."""

    def __init__(self, values: Iterable[str] = (), /) -> None:
        self._values = frozenset(self._fold(value) for value in values)

    @staticmethod
    def _fold(value: str) -> str:
        try:
            return cast(_CaseFoldable[str], value).casefold()
        except AttributeError, TypeError:
            raise TypeError(f'{type(value).__name__!r} object is not case-foldable') from None

    def __contains__(self, value: object, /) -> bool:
        return isinstance(value, str) and value.casefold() in self._values

    def __iter__(self, /) -> Iterator[str]:
        return iter(self._values)

    def __len__(self, /) -> int:
        return len(self._values)

    def __repr__(self) -> str:
        return f'{type(self).__name__}{repr(self._values).removeprefix("frozenset")}'


class CaseFoldDict[VT](MutableMapping[str, VT]):
    """A mapping whose keys support Unicode case-folded lookups."""

    def __init__(self, other: _UpdateSource[VT] = (), /, **kwargs: VT) -> None:
        self._data: dict[str, VT] = {}
        self.update(other, **kwargs)

    def __contains__(self, key: object, /) -> bool:
        try:
            key = cast(_CaseFoldable[object], key).casefold()
        except AttributeError, TypeError:
            return False
        return key in self._data

    def __getitem__(self, key: str, /) -> VT:
        try:
            key = key.casefold()
        except AttributeError, TypeError:
            raise KeyError(key) from None
        return self._data[key]

    def __setitem__(self, key: str, value: VT, /) -> None:
        try:
            key = key.casefold()
        except AttributeError, TypeError:
            raise TypeError(f'{type(key).__name__!r} object is not case-foldable') from None
        self._data[key] = value

    def __delitem__(self, key: str, /) -> None:
        try:
            key = key.casefold()
        except AttributeError, TypeError:
            raise KeyError(key) from None
        del self._data[key]

    @overload
    def get(self, key: str, /) -> VT | None: ...

    @overload
    def get(self, key: str, /, default: VT) -> VT: ...

    @overload
    def get[T](self, key: str, /, default: T) -> VT | T: ...

    def get[T](self, key: str, /, default: T = None) -> VT | T:
        try:
            key = key.casefold()
        except AttributeError, TypeError:
            return default
        return self._data.get(key, default)

    def update(self, other: _UpdateSource[VT] = (), /, **kwargs: VT) -> None:
        if isinstance(other, CaseFoldDict):
            self._data.update(other._data)  # noqa: SLF001
        else:
            super().update(other)
        for key, value in kwargs.items():
            self[key] = value

    @overload
    def pop(self, key: str, /) -> VT: ...

    @overload
    def pop(self, key: str, /, default: VT) -> VT: ...

    @overload
    def pop[T](self, key: str, /, default: T) -> VT | T: ...

    def pop[T](self, key: str, /, default: T | _MISSING = _MISSING) -> VT | T:
        try:
            key = key.casefold()
        except AttributeError, TypeError:
            if default is _MISSING:
                raise KeyError(key) from None
            return default
        if default is _MISSING:
            return self._data.pop(key)
        return self._data.pop(key, default)

    def clear(self, /) -> None:
        self._data.clear()

    def copy(self, /) -> Self:
        return type(self)(self)

    @classmethod
    def fromkeys(cls, iterable: Iterable[str], value: VT = None, /) -> Self:
        return cls(zip(iterable, repeat(value)))

    def __len__(self, /) -> int:
        return len(self._data)

    def __iter__(self, /) -> Iterator[str]:
        return iter(self._data)

    @recursive_repr()
    def __repr__(self) -> str:
        return f'{type(self).__name__}({self._data!r})'
