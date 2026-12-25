"""Write Dialog definitions with optional formatting."""

lazy from collections.abc import Callable
lazy from typing import IO, Literal

import regex

from ._syntax import VALUE_PARTS, expand_portrait_displays, validate_definition_key
lazy from .types import DialogEntries

type PortraitFormat = Literal['display', 'command']

_LEADING_WHITESPACE = regex.compile(r'\A\s+')


def _format_portraits(line: str, portrait: PortraitFormat) -> str:
    changes: list[tuple[int, int, str]] = []

    def convert(match: regex.Match[str]) -> str:
        token = match[0]
        if (
            portrait == 'display'
            and match.lastgroup == 'command'
            and token.startswith('{portrait ')
        ):
            candidate = '[' + token[len('{portrait ') : -1] + ']'
            group = 'portrait_display'
        elif portrait == 'command' and match.lastgroup == 'portrait_display':
            candidate = expand_portrait_displays(token)
            group = 'command'
        else:
            return token
        parsed = VALUE_PARTS.fullmatch(candidate)
        if parsed is None or parsed.lastgroup != group:
            return token
        changes.append((match.start(), match.end(), candidate))
        return candidate

    formatted = VALUE_PARTS.sub(convert, line)
    if not changes:
        return line
    expanded = expand_portrait_displays(line)
    if expand_portrait_displays(formatted) == expanded:
        return formatted

    # Brackets can interact with neighboring text. Keep safe changes in source order.
    offset = 0
    for start, end, replacement in changes:
        candidate = line[: start + offset] + replacement + line[end + offset :]
        if expand_portrait_displays(candidate) == expanded:
            line = candidate
            offset += len(replacement) - (end - start)
    return line


def dumps(
    data: DialogEntries,
    /,
    *,
    indent: int | str | None = None,
    separators: tuple[str, str] | None = None,
    sort_keys: bool = False,
    key: Callable[[str], str] | None = None,
    portrait: PortraitFormat | None = None,
) -> str:
    """Format definitions, preserving raw value text unless an option is set."""
    if portrait is not None and portrait not in ('display', 'command'):
        raise ValueError(f'Unknown Dialog portrait format: {portrait!r}.')
    item_sep, key_sep = ('\n', '=') if separators is None else separators
    indentation = ' ' * indent if isinstance(indent, int) else indent
    items = [(name if key is None else key(name), value) for name, value in data.items()]
    if sort_keys:
        items.sort(key=lambda item: item[0])

    definitions: list[str] = []
    for name, value in items:
        validate_definition_key(name)
        first, *continuations = value.split('\n')
        if separators is not None:
            first = _LEADING_WHITESPACE.sub('', first)
        if indentation is not None:
            continuations = [
                indentation + _LEADING_WHITESPACE.sub('', line) for line in continuations
            ]
        lines = [first, *continuations]
        if portrait is not None:
            lines = [_format_portraits(line, portrait) for line in lines]
        definitions.append(name + key_sep + '\n'.join(lines))
    return item_sep.join(definitions)


def dump(
    data: DialogEntries,
    stream: IO[str],
    /,
    *,
    indent: int | str | None = None,
    separators: tuple[str, str] | None = None,
    sort_keys: bool = False,
    key: Callable[[str], str] | None = None,
    portrait: PortraitFormat | None = None,
) -> None:
    """Write formatted definitions to a caller-owned text stream."""
    stream.write(
        dumps(
            data,
            indent=indent,
            separators=separators,
            sort_keys=sort_keys,
            key=key,
            portrait=portrait,
        )
    )
