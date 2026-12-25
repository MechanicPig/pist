"""Concrete syntax and editing for one Celeste Dialog document."""

from dataclasses import dataclass, field
lazy from collections.abc import Iterable
lazy from typing import IO

from ._syntax import (
    REFERENCE,
    TRIVIA,
    VALUE_PARTS,
    source_lines,
    split_definition,
    validate_definition_key,
)


@dataclass(slots=True)
class Comment:
    text: str


@dataclass(slots=True)
class BlankLine:
    text: str = ''


@dataclass(slots=True)
class Reference:
    key: str
    spacing: str = ''


@dataclass(slots=True)
class Command:
    parts: list[CommandPart]

    def __init__(self, *parts: CommandPart) -> None:
        self.parts = _join_text(parts)

    def __repr__(self) -> str:
        return _parts_repr(self)


@dataclass(slots=True)
class PortraitDisplay:
    parts: list[CommandPart]

    def __init__(self, *parts: CommandPart) -> None:
        self.parts = _join_text(parts)

    def __repr__(self) -> str:
        return _parts_repr(self)


ref = Reference
cmd = Command

type CommandPart = str | Reference
type Part = str | Reference | Command | PortraitDisplay
type Trivia = Comment | BlankLine


def _parts_repr(node: Command | PortraitDisplay | ValueLine, /) -> str:
    return f'{type(node).__name__}({", ".join(map(repr, node.parts))})'


def _join_text[T](parts: Iterable[str | T], /) -> list[str | T]:
    joined: list[str | T] = []
    strings: list[str] = []
    for part in parts:
        if isinstance(part, str):
            if part:
                strings.append(part)
        else:
            if strings:
                joined.append(''.join(strings))
                strings.clear()
            joined.append(part)
    if strings:
        joined.append(''.join(strings))
    return joined


@dataclass(slots=True)
class ValueLine:
    parts: list[Part]

    def __init__(self, *parts: Part) -> None:
        self.parts = _join_text(parts)

    def __repr__(self) -> str:
        return _parts_repr(self)


@dataclass(slots=True)
class Entry:
    leading_lines: list[Trivia] = field(default_factory=list, kw_only=True)
    indent: str = field(default='', kw_only=True)
    key: str
    value: list[ValueLine | Trivia]


@dataclass
class Document:
    """Unattached opening lines, entries, and trailing trivia."""

    header: list[ValueLine | Trivia] = field(default_factory=list, kw_only=True)
    body: list[Entry] = field(default_factory=list)
    footer: list[Trivia] = field(default_factory=list)


def _parse_command_parts(text: str) -> list[CommandPart]:
    start = 0
    parts: list[CommandPart] = []
    for match in REFERENCE.finditer(text):
        parts.append(text[start : match.start()])
        parts.append(Reference(match['key'], match['spacing']))
        start = match.end()
    parts.append(text[start:])
    return parts


def _parse_value_line(text: str) -> ValueLine:
    start = 0
    parts: list[Part] = []
    for match in VALUE_PARTS.finditer(text):
        parts.append(text[start : match.start()])
        if match.lastgroup == 'reference':
            parts.append(Reference(match['key'], match['spacing']))
        else:
            node = PortraitDisplay if match.lastgroup == 'portrait_display' else Command
            parts.append(node(*_parse_command_parts(match[0][1:-1])))
        start = match.end()
    parts.append(text[start:])
    return ValueLine(*parts)


def compose(source: str | IO[str], /) -> Document:
    """Parse a Dialog document from text or the current position of a caller-owned stream."""
    string = source if isinstance(source, str) else source.read()
    header: list[ValueLine | Trivia] = []
    body: list[Entry] = []
    pending: list[Trivia] = []
    for line in source_lines(string):
        if (trivia := TRIVIA.match(line)) is not None:
            pending.append(Comment(line) if trivia['comment'] else BlankLine(line))
        elif (definition := split_definition(line)) is not None:
            indent, key, value = definition
            body.append(
                Entry(key, [_parse_value_line(value)], indent=indent, leading_lines=pending)
            )
            pending = []
        elif body:
            body[-1].value.extend(pending)
            body[-1].value.append(_parse_value_line(line))
            pending = []
        else:
            header.extend(pending)
            header.append(_parse_value_line(line))
            pending = []
    if not body:
        header.extend(pending)
        return Document(header=header)
    return Document(body, pending, header=header)


def _format_text_part(part: CommandPart) -> str:
    if isinstance(part, str):
        return part
    if isinstance(part, Reference):
        return f'{{+{part.spacing}{part.key}}}'
    raise TypeError(f'Invalid Dialog text part: {type(part).__name__}.')


def _format_trivia(line: Trivia) -> str:
    if isinstance(line, (Comment, BlankLine)):
        return line.text
    raise TypeError(f'Invalid Dialog trivia: {type(line).__name__}.')


def _format_line(line: ValueLine | Trivia) -> str:
    if not isinstance(line, ValueLine):
        return _format_trivia(line)
    parts: list[str] = []
    for part in line.parts:
        if isinstance(part, (Command, PortraitDisplay)):
            text = ''.join(map(_format_text_part, part.parts))
            parts.append(f'[{text}]' if isinstance(part, PortraitDisplay) else f'{{{text}}}')
        else:
            parts.append(_format_text_part(part))
    return ''.join(parts)


def serialize(doc: Document, /) -> str:
    """Serialize a document using LF between its line fragments."""
    lines = list(map(_format_line, doc.header))
    for entry in doc.body:
        validate_definition_key(entry.key)
        lines.extend(map(_format_trivia, entry.leading_lines))
        values = iter(entry.value)
        first = next(values, None)
        if not isinstance(first, ValueLine):
            raise TypeError('The first line of a Dialog entry must be a ValueLine.')
        lines.append(f'{entry.indent}{entry.key}={_format_line(first)}')
        lines.extend(map(_format_line, values))
    lines.extend(map(_format_trivia, doc.footer))
    return '\n'.join(lines)
