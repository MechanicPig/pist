"""Shared primitive parsing without domain-specific storage bounds."""

import pytest
from pydantic import TypeAdapter, ValidationError

from berries.pydantic_types import DecimalInt, JsonObject, NonEmptyStr


def test_json_object_accepts_nested_values_and_requires_an_object_root() -> None:
    adapter = TypeAdapter(JsonObject)
    data = b'{"cells":[null,0,true,{"name":"Map"}]}'
    value = adapter.validate_json(data)
    assert value == {'cells': [None, 0, True, {'name': 'Map'}]}
    assert adapter.validate_json(adapter.dump_json(value)) == value
    with pytest.raises(ValidationError):
        adapter.validate_json(b'[]')
    with pytest.raises(ValidationError):
        adapter.validate_python({'cells': [object()]})


def test_non_empty_str_preserves_whitespace() -> None:
    adapter = TypeAdapter(NonEmptyStr)
    assert adapter.validate_python(' ') == ' '
    with pytest.raises(ValidationError):
        adapter.validate_python('')


@pytest.mark.parametrize('value', (0, 1, -1, 2**100, -(2**100)))
def test_decimal_int_accepts_native_and_decimal_text(value: int) -> None:
    adapter = TypeAdapter(DecimalInt)
    assert adapter.validate_python(value) == adapter.validate_python(str(value)) == value
    assert adapter.validate_python('01') == 1


@pytest.mark.parametrize('value', (True, False, None, 1.0, '1.0', '+1', ' 1 ', '1_000'))
def test_decimal_int_rejects_other_input(value: object) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(DecimalInt).validate_python(value)
