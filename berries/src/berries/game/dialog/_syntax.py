"""Shared lexical rules for Celeste Dialog text."""

lazy from collections.abc import Iterator

import regex
from collex import FrozenCaseFoldSet

from berries.file_io import BOM_CHAR

_ASCII_IDENTIFIER = regex.compile(r'\w*', regex.ASCII)
NEWLINE = regex.compile(r'\r\n|\r|\n')
# Everest uses .NET's \w categories, matched against individual UTF-16 code units.
_DEFINITION_KEY = regex.compile(r'[[\p{L}\p{Mn}\p{Nd}\p{Pc}]&&[\u0000-\uffff]]+', regex.VERSION1)
_DEFINITION = regex.compile(rf'\s*(?P<key>{_DEFINITION_KEY.pattern})=', regex.VERSION1)
TRIVIA = regex.compile(r'\s*(?:(?P<comment>#)|\Z)')
REFERENCE = regex.compile(r'\{\+(?P<spacing>\s*)(?P<key>.*?)\}')
PORTRAIT_DISPLAY = regex.compile(r'\[(?P<content>[^\[\\]*(?:\\.[^\]\\]*)*)\]')
VALUE_PARTS = regex.compile(
    rf'(?P<reference>{REFERENCE.pattern})|(?P<portrait_display>{PORTRAIT_DISPLAY.pattern})'
    r'|(?P<command>\{(?:[^{}]|\{\+[^{}]*\})*\})'
)
SETTINGS = FrozenCaseFoldSet(
    {'language', 'icon', 'order', 'font', 'split_regex', 'commas', 'periods'}
)


def is_identifier(key: str, *, ascii: bool = False) -> bool:
    """Check for a nonempty Dialog definition key as recognized by Language.FromTxt.

    With ascii=True, use Everest's Dialog.IsValidId diagnostic, which accepts
    the empty string and only permits ASCII letters, digits and underscores.
    """
    pattern = _ASCII_IDENTIFIER if ascii else _DEFINITION_KEY
    return pattern.fullmatch(key) is not None


def validate_definition_key(key: str) -> None:
    """Reject keys that would change the meaning of a serialized assignment."""
    if not is_identifier(key):
        raise ValueError(f'Invalid Dialog definition key: {key!r}')


def expand_portrait_displays(line: str) -> str:
    """Replace portrait display syntax in one physical line."""
    return PORTRAIT_DISPLAY.sub(r'{portrait \g<content>}', line)


def source_lines(string: str) -> Iterator[str]:
    """Split physical lines and retain the final empty fragment, if present."""
    # A BOM left by decoding would prevent recognition of the first definition or comment.
    string = string.removeprefix(BOM_CHAR)
    if not string:
        return
    start = 0
    for newline in NEWLINE.finditer(string):
        yield string[start : newline.start()]
        start = newline.end()
    yield string[start:]


def split_definition(line: str) -> tuple[str, str, str] | None:
    """Return indentation, key and exact assignment value."""
    if (match := _DEFINITION.match(line)) is None:
        return None
    return line[: match.start('key')], match['key'], line[match.end() :]
