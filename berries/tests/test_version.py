from copy import copy, deepcopy
from enum import StrEnum

import pytest

from berries.game.version import Version


@pytest.mark.parametrize('parts', [(0, 0), (1, 4, 0), (1, 4, 0, 2**31 - 1)])
def test_constructor_preserves_component_count(parts: tuple[int, ...]) -> None:
    text = '.'.join(map(str, parts))
    version = Version(*parts)
    parsed = Version(text)
    assert repr(version) == f'Version{parts!r}'
    assert str(version) == version.text == text
    assert version == parsed
    assert hash(version) == hash(parsed)
    assert repr(version) == f'Version{parts!r}'
    assert repr(parsed) == f'Version({text!r})'
    assert version.as_tuple() == parts + (-1,) * (4 - len(parts))
    assert (version.major, version.minor, version.build, version.revision) == version.as_tuple()


@pytest.mark.parametrize('version', [Version(1, 2), Version('01.02-preview')])
def test_constructor_and_copy_reuse_immutable_version(version: Version) -> None:
    assert Version(version) is version
    assert copy(version) is version
    assert deepcopy(version) is version


@pytest.mark.parametrize('text', ['01.02-preview', "1.2-a'b"])
def test_text_constructor_preserves_spelling(text: str) -> None:
    version = Version(text)
    assert version.as_tuple() == (1, 2, -1, -1)
    assert str(version) == '1.2'
    assert version.text == text
    assert repr(version) == f'Version({text!r})'


def test_string_subclasses_preserve_the_underlying_text() -> None:
    class Tag(StrEnum):
        BETA = '01.02-beta'

        def __str__(self) -> str:
            return self.name

    version = Version(Tag.BETA)
    assert version.text == '01.02-beta'
    assert f'{version}' == '1.2'
    assert repr(version) == "Version('01.02-beta')"


def test_text_constructor_rejects_component_overflow() -> None:
    with pytest.raises(ValueError):
        Version('1.2.2147483648-preview')


@pytest.mark.parametrize('parts', [(), (1,), (1, 2, 3, 4, 5), (1, 2, -1), (1, 2**31)])
def test_constructor_rejects_invalid_versions(parts: tuple[int, ...]) -> None:
    with pytest.raises(ValueError):
        Version(*parts)


@pytest.mark.parametrize('parts', [(True,), (1, True)])
def test_constructor_rejects_boolean_components(parts: tuple[int, ...]) -> None:
    with pytest.raises(TypeError):
        Version(*parts)


@pytest.mark.parametrize('text', ['01.02', ' +1. +2 ', '1.2-preview'])
def test_equality_and_hash_use_only_numeric_components(text: str) -> None:
    version = Version(1, 2)
    parsed = Version(text)
    assert parsed == version
    assert hash(parsed) == hash(version)
    assert str(parsed) == str(version) == '1.2'
    assert parsed.text == text


def test_version_tuple_distinguishes_missing_and_zero_components() -> None:
    assert len({Version(1, 2), Version(1, 2, 0), Version(1, 2, 0, 0)}) == 3
    assert Version(1, 2).as_tuple() < Version(1, 2, 0).as_tuple() < Version(1, 2, 0, 0).as_tuple()


def test_version_components_are_read_only() -> None:
    version = Version(1, 2)
    with pytest.raises(AttributeError):
        version.minor = 3  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(AttributeError):
        version.text = '1.3'  # pyright: ignore[reportAttributeAccessIssue]
    assert not hasattr(version, 'raw')
