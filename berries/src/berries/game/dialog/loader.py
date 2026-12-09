"""Read Dialog values and apply the game's text processing stages.

For game text, normalize the raw values, resolve references, then clean the
commands. Each operation can also be used on its own.
"""

from collections.abc import Callable, Iterator
from pathlib import Path, PurePath
from typing import IO, Literal
from zipfile import BadZipFile

import regex
from collex import CaseFoldDict

from berries.game.content import DIALOG_DIR, ContentEntry

from ._syntax import (
    NEWLINE,
    REFERENCE,
    SETTINGS,
    TRIVIA,
    expand_portrait_displays,
    source_lines,
    split_definition,
)
from .catalog import Catalog, Dialog, FrozenDialog
from .keys import language_from_filename

type LoadMode = Literal['raw', 'normalized', 'resolved', 'cleaned']
type _Stage = Callable[[Dialog], None]

# Match .NET whitespace semantics rather than Python's str.strip().
_TRIM = regex.compile(r'\A\s+|(?<!\s)\s+\Z')
_COMMAND_ONLY = regex.compile(r'(?:\{[^}]*\}\s*)*')
_COMMAND = regex.compile(r'\{.*?\}', regex.REVERSE)
_MISSING = '[XXX]'


def normalize(value: str, /) -> str:
    """Trim source lines, expand portrait shorthand and escapes, and add implicit breaks."""
    parts: list[str] = []
    previous = ''
    # The game sees the assignment itself as text, even for a command-only value.
    previous_commands = False
    for i, line in enumerate(NEWLINE.split(value)):
        line = expand_portrait_displays(_TRIM.sub('', line)).replace(r'\#', '#')
        if not line:
            continue
        if parts and not previous.endswith(('{break}', '{n}')) and not previous_commands:
            parts.append('{break}')
        previous = line
        previous_commands = i != 0 and bool(_COMMAND_ONLY.fullmatch(line))
        parts.append(line)
    return ''.join(parts)


def normalize_all(data: Dialog, /) -> None:
    """Normalize each value in place."""
    for key, value in data.items():
        data[key] = normalize(value)


def _resolve(
    value: str,
    env: Dialog | FrozenDialog,
    resolved: dict[str, str],
    key: str | None = None,
) -> str:
    if '{+' not in value:
        return value

    active: set[str] = set() if key is None else {key}
    stack = [(key, value, REFERENCE.finditer(value))]

    def substitute(match: regex.Match[str]) -> str:
        target = match['key'].casefold()
        return _MISSING if target in active else resolved.get(target, _MISSING)

    while True:
        key, value, matches = stack[-1]
        if (match := next(matches, None)) is not None:
            target = match['key'].casefold()
            if target not in active and target not in resolved:
                nested = env.get(target)
                if nested is None:
                    resolved[target] = _MISSING
                elif '{+' not in nested:
                    resolved[target] = nested
                else:
                    active.add(target)
                    stack.append((target, nested, REFERENCE.finditer(nested)))
            continue

        expanded = REFERENCE.sub(substitute, value)
        if key is not None:
            resolved[key] = expanded
            active.remove(key)
        stack.pop()
        if not stack:
            return expanded


def resolve(value: str, env: Dialog | FrozenDialog, /) -> str:
    """Resolve references and substitute their values without modifying the environment.

    Missing references and cycles end at ``[XXX]``. The starting string is
    anonymous, so a cycle can expand differently than in ``resolve_all()``.
    """
    return _resolve(value, env, {})


def resolve_all(data: Dialog, /) -> None:
    """Resolve and substitute references in place, reusing resolved values.

    Missing references and cycles end at ``[XXX]``. Cycle expansion can depend
    on which entry is visited first and can differ from ``resolve()``.
    """
    resolved: dict[str, str] = {}
    for key, value in data.items():
        if (expanded := resolved.get(key)) is None:
            expanded = _resolve(value, data, resolved, key)
        data[key] = expanded


def clean(value: str, /, *, newline: str = '\n', newpage: str = '\f') -> str:
    """Remove commands, retaining explicit line and page breaks."""
    if '{' not in value:
        return value

    separators = {'{n}': newline, '{break}': newpage}
    return _COMMAND.sub(lambda match: separators.get(match[0], ''), value)


def clean_all(data: Dialog, /, *, newline: str = '\n', newpage: str = '\f') -> None:
    """Clean commands in place without normalizing or expanding references."""
    for key, value in data.items():
        data[key] = clean(value, newline=newline, newpage=newpage)


def _stages(mode: LoadMode, /) -> tuple[_Stage, ...]:
    match mode:
        case 'raw':
            return ()
        case 'normalized':
            return (normalize_all,)
        case 'resolved':
            return normalize_all, resolve_all
        case 'cleaned':
            return normalize_all, resolve_all, clean_all
        case _:
            raise ValueError(f'Unknown Dialog load mode: {mode!r}.')


def _load_raw(string: str, /) -> Dialog:
    entries: Dialog = CaseFoldDict()
    key: str | None = None
    value: list[str] = []
    for line in source_lines(string):
        if TRIVIA.match(line) is not None:
            continue
        if (definition := split_definition(line)) is None:
            if key is not None:
                value.append(line)
            continue

        if key is not None:
            entries[key] = '\n'.join(value)
        _, key, first = definition
        if key in SETTINGS:
            key = None
        else:
            value = [first]
    if key is not None:
        entries[key] = '\n'.join(value)
    return entries


def _loads(string: str, stages: tuple[_Stage, ...], /) -> Dialog:
    entries = _load_raw(string)
    for stage in stages:
        stage(entries)
    return entries


def loads(string: str, /, *, mode: LoadMode = 'cleaned') -> Dialog:
    """Read definitions up to the requested stage. An unknown mode raises ValueError."""
    return _loads(string, _stages(mode))


def load(stream: IO[str], /, *, mode: LoadMode = 'cleaned') -> Dialog:
    """Read Dialog text from the current position of a caller-owned stream."""
    stages = _stages(mode)
    return _loads(stream.read(), stages)


class DialogReadError(Exception):
    """A Dialog directory or file could not be enumerated, read or parsed."""

    def __init__(self, root: Path, file_path: PurePath, cause: Exception) -> None:
        self.root = root
        self.file_path = file_path
        self.cause = cause
        super().__init__(f'Unable to read Dialog {root} / {file_path}: {cause}')


def _handle_read_error(
    entry: ContentEntry,
    cause: Exception,
    on_error: Callable[[DialogReadError], None] | None,
) -> None:
    error = DialogReadError(entry.root, entry.at, cause)
    if on_error is None:
        raise error from cause
    on_error(error)


def _iter_entries(
    directory: ContentEntry, on_error: Callable[[DialogReadError], None] | None
) -> Iterator[ContentEntry]:
    """Report expected enumeration failures without intercepting consumer errors."""
    try:
        yield from directory.iterdir()
    except (OSError, BadZipFile, KeyError) as error:
        _handle_read_error(directory, error, on_error)


def load_dir(
    directory: ContentEntry,
    *,
    mode: LoadMode = 'cleaned',
    encoding: str = 'utf-8-sig',
    strict: bool = False,
    on_error: Callable[[DialogReadError], None] | None = None,
) -> Catalog:
    """Read supported language files directly inside one directory without closing its source.

    Merge definitions per language before applying the selected mode. Use raw or
    normalized mode to defer resolution until other directories have been merged.

    Missing directories return an empty mapping. Strict mode requires the exact
    directory name Dialog, independently of error handling. Expected enumeration,
    reading or parsing failures raise DialogReadError by default. With on_error,
    the callback receives the source location and original cause immediately;
    returning continues with successful files, while raising aborts the read.
    Unknown modes raise ValueError before accessing the directory. Invalid
    encoding configuration and programming errors propagate unchanged.
    """
    stages = _stages(mode)
    if strict and directory.name != DIALOG_DIR.name:
        raise ValueError(f'Expected a directory named {DIALOG_DIR.name!r}: {directory.at!r}')
    if not directory.is_dir():
        if directory.exists():
            raise NotADirectoryError(f'{directory.root} / {directory.at}')
        return {}
    dialogs: Catalog = {}
    for path in _iter_entries(directory, on_error):
        if (lang := language_from_filename(path.name)) is None:
            continue
        try:
            if not path.is_file():
                continue
            text = path.read_text(encoding=encoding)
        except (OSError, UnicodeDecodeError, BadZipFile, KeyError) as error:
            _handle_read_error(path, error, on_error)
            continue
        try:
            parsed = _load_raw(text)
        except ValueError as error:
            _handle_read_error(path, error, on_error)
            continue
        entries = dialogs.get(lang)
        if entries is None:
            entries = CaseFoldDict()
            dialogs[lang] = entries
        entries.update(parsed)
    for entries in dialogs.values():
        for stage in stages:
            stage(entries)
    return dialogs
