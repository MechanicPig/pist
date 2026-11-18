from dataclasses import dataclass

import pytest

from berries.containers import (
    CaseFoldDict,
    FrozenCaseFoldSet,
    IdentityDict,
)


def test_identity_dict_keeps_equal_unhashable_keys_separate() -> None:
    first: list[int] = [1]
    second = first.copy()
    values = IdentityDict(((first, 'first'), (second, 'second')))
    assert list(map(id, values)) == [id(first), id(second)]
    assert values.get(first.copy()) is None
    assert values[first] == 'first'
    assert values.pop(second) == 'second'
    assert values == IdentityDict(((first, 'first'),))
    assert values != IdentityDict(((second, 'first'),))


def test_identity_dict_repr_shows_entries_and_handles_recursion() -> None:
    class NamedDict(IdentityDict[list[int], object]):
        pass

    first, second = [1], [1]
    mapping = NamedDict()
    mapping[first] = 'first'
    mapping[second] = mapping
    assert repr(mapping) == "NamedDict([([1], 'first'), ([1], ...)])"


def test_identity_dict_comparison_is_defined_for_identity_dicts() -> None:
    @dataclass(frozen=True)
    class Key:
        number: int

    first, second = Key(1), Key(1)
    values = IdentityDict(((first, [1]),))
    assert values == IdentityDict(((first, [1]),))
    assert values != IdentityDict(((second, [1]),))
    assert values != IdentityDict(((first, [2]),))
    assert values.__eq__({first: [1]}) is NotImplemented


def test_identity_dict_constructor_accepts_mappings() -> None:
    first, second = [1], [1]
    original = IdentityDict(((first, 'first'), (second, 'second')))
    copied = IdentityDict(original)
    assert copied == original
    assert list(map(id, copied)) == [id(first), id(second)]
    del copied[first]
    assert original[first] == 'first'
    assert copied[second] == 'second'

    key = object()
    values = IdentityDict({key: 'value'})
    assert values[key] == 'value'


def test_identity_dict_update_preserves_distinct_keys_and_subclass_writes() -> None:
    first, second = [1], [1]
    original = IdentityDict(((first, 'new'), (second, 'second')))
    values: IdentityDict[list[int], str] = IdentityDict(((first, 'old'),))
    values.update(original)
    values.update(values)
    assert list(map(id, values)) == [id(first), id(second)]
    assert values[first] == 'new'
    assert values[second] == 'second'

    class UpperValues(IdentityDict[list[int], str]):
        def __setitem__(self, key: list[int], value: str, /) -> None:
            super().__setitem__(key, value.upper())

    assert UpperValues(original)[first] == 'NEW'


def test_identity_dict_update_accepts_keys_protocol_and_keywords() -> None:
    class Source:
        def keys(self) -> tuple[str]:
            return ('key',)

        def __getitem__(self, key: str, /) -> int:
            return len(key)

    values: IdentityDict[str, int] = IdentityDict()
    values.update(Source(), extra=4)
    assert list(values.items()) == [('key', 3), ('extra', 4)]
    values.update(last=5)
    assert list(values.values()) == [3, 4, 5]


class CaseFoldableKey:
    def __init__(self, value: str) -> None:
        self.value = value

    def casefold(self) -> str:
        return self.value.casefold()


def test_case_fold_dict_accepts_case_foldable_keys() -> None:
    values: CaseFoldDict[str] = CaseFoldDict()
    key = CaseFoldableKey('Straße')

    values[key] = 'value'  # type: ignore[index]

    assert key in values
    assert values[key] == 'value'  # type: ignore[index]
    assert values.get(key) == 'value'  # type: ignore[arg-type]
    assert values.pop(key) == 'value'  # type: ignore[arg-type]


def test_case_fold_dict_handles_non_case_foldable_keys_as_mapping_keys() -> None:
    values: CaseFoldDict[str] = CaseFoldDict()
    key = object()

    assert key not in values
    assert values.get(key, 'default') == 'default'  # type: ignore[arg-type]
    assert values.pop(key, 'default') == 'default'  # type: ignore[arg-type]
    with pytest.raises(KeyError):
        values[key]  # type: ignore[index]
    with pytest.raises(KeyError):
        del values[key]  # type: ignore[arg-type]
    with pytest.raises(KeyError):
        values.pop(key)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match='not case-foldable'):
        values[key] = 'value'  # type: ignore[index]


def test_case_fold_dict_pop_distinguishes_missing_default_from_none() -> None:
    values: CaseFoldDict[object] = CaseFoldDict()

    assert values.pop('missing', None) is None
    assert values.pop('missing', default=None) is None
    with pytest.raises(KeyError):
        values.pop('missing')


def test_case_fold_dict_copy_and_update_keep_independent_storage() -> None:
    original = CaseFoldDict({'First': 1})
    branch = original.copy()
    branch.update(CaseFoldDict({'SECOND': 2}))
    branch['FIRST'] = 3
    assert dict(original) == {'first': 1}
    assert dict(branch) == {'first': 3, 'second': 2}
    assert branch.pop('SECOND', default=None) == 2
    assert len(branch) == 1
    assert repr(branch) == "CaseFoldDict({'first': 3})"


def test_frozen_case_fold_set() -> None:
    values = FrozenCaseFoldSet({'Straße', 'Everest'})

    assert 'STRASSE' in values
    assert 'everest' in values
    assert 'Celeste' not in values
    assert len(values) == 2
    assert repr(FrozenCaseFoldSet()) == 'FrozenCaseFoldSet()'
    assert repr(FrozenCaseFoldSet({'Everest'})) == "FrozenCaseFoldSet({'everest'})"
    assert repr(FrozenCaseFoldSet({'frozenset'})) == "FrozenCaseFoldSet({'frozenset'})"
    with pytest.raises(TypeError, match='not case-foldable'):
        FrozenCaseFoldSet([1])  # type: ignore[list-item]
