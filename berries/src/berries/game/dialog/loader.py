"""Read Dialog values and apply the game's text processing stages.

For game text, normalize the raw values, resolve references, then clean the
commands. Each operation can also be used on its own.
"""

lazy from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
lazy from pathlib import PurePath
lazy from typing import IO, Literal

import regex
from collex import CaseFoldDict, FrozenCaseFoldDict
lazy from collex import CaseFoldMapping

import berries.filesystem as fs
from berries.utils import format_error

from ._syntax import (
    NEWLINE,
    REFERENCE,
    SETTINGS,
    TRIVIA,
    expand_portrait_displays,
    source_lines,
    split_definition,
)
lazy from .types import Dialog

type LoadMode = Literal['raw', 'normalized', 'resolved', 'cleaned']
type _Stage = Callable[[Dialog], None]

LANG_FILENAMES = frozendict(
    {  # pyright: ignore[reportCallIssue]
        'pt-br': 'Brazilian Portuguese.txt',
        'en': 'English.txt',
        'fr': 'French.txt',
        'de': 'German.txt',
        'it': 'Italian.txt',
        'ja': 'Japanese.txt',
        'ko': 'Korean.txt',
        'ru': 'Russian.txt',
        'zh-cn': 'Simplified Chinese.txt',
        'es': 'Spanish.txt',
    }
)
_LANG_BY_STEM = FrozenCaseFoldDict(
    (filename.removesuffix('.txt'), lang) for lang, filename in LANG_FILENAMES.items()
)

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
    env: CaseFoldMapping[str],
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


def resolve(value: str, env: CaseFoldMapping[str], /) -> str:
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

    seps = {'{n}': newline, '{break}': newpage}
    return _COMMAND.sub(lambda match: seps.get(match[0], ''), value)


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


def iter_definitions(string: str, /) -> Iterator[tuple[int, str, str]]:
    """Yield one-based line, original key and raw value, including repeated definitions."""
    key: str | None = None
    start = 0
    value: list[str] = []
    for i, line in enumerate(source_lines(string), 1):
        if TRIVIA.match(line) is not None:
            continue
        if (definition := split_definition(line)) is None:
            if key is not None:
                value.append(line)
            continue

        if key is not None:
            yield start, key, '\n'.join(value)
        _, key, first = definition
        if key in SETTINGS:
            key = None
        else:
            start = i
            value = [first]
    if key is not None:
        yield start, key, '\n'.join(value)


def _load_raw(string: str, /) -> Dialog:
    entries: Dialog = CaseFoldDict()
    for _, key, value in iter_definitions(string):
        entries[key] = value
    return entries


def _loads(string: str, stages: Iterable[_Stage], /) -> Dialog:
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

    def __init__(self, path: PurePath | fs.CompositePath, cause: Exception) -> None:
        self.path = path
        self.cause = cause
        super().__init__(f'Unable to read Dialog {path}: {format_error(cause)}')


def _handle_read_error(
    entry: fs.ReadableFile,
    cause: Exception,
    on_error: Callable[[DialogReadError], None] | None,
    *,
    directory: fs.ReadablePath | None = None,
) -> None:
    path = fs.location(entry) if directory is None else fs.location(directory) / entry.name
    error = DialogReadError(path, cause)
    if on_error is None:
        raise error from cause
    on_error(error)


def _iter_entries(
    directory: fs.ReadablePath,
    on_error: Callable[[DialogReadError], None] | None,
) -> Iterator[fs.ReadablePath]:
    """Report expected enumeration failures without intercepting consumer errors."""
    try:
        yield from directory.iterdir()
    except fs.read_errors(directory) as error:
        _handle_read_error(directory, error, on_error)


def lang_from_filename(filename: str) -> str | None:
    """Identify a supported Everest Dialog language filename.

    Everest requires a lowercase ``.txt`` extension and matches the stem without regard to case.
    """
    stem = filename.removesuffix('.txt')
    if stem == filename:
        return None
    return _LANG_BY_STEM.get(stem)


def load_files(
    files: Iterable[fs.ReadableFile],
    *,
    mode: LoadMode = 'cleaned',
    encoding: str = 'utf-8-sig',
    languages: Collection[str] | None = None,
    on_error: Callable[[DialogReadError], None] | None = None,
) -> dict[str, Dialog]:
    """Read language files in supplied order and evaluate after merging each language."""
    return _load_files(files, _stages(mode), encoding, languages, on_error)


def load_dir(
    directory: fs.ReadablePath,
    *,
    mode: LoadMode = 'cleaned',
    encoding: str = 'utf-8-sig',
    languages: Collection[str] | None = None,
    on_error: Callable[[DialogReadError], None] | None = None,
) -> dict[str, Dialog]:
    """Read supported language files directly inside one directory without closing its source.

    Diagnostics use the directory's location and the failing child's name.
    For custom readers only the directory name is known.
    If languages are supplied, read only files for those language codes.
    Merge definitions per language before applying the selected mode. Use raw or
    normalized mode to defer resolution until other directories have been merged.

    The directory may have any name. Missing directories return an empty mapping.
    Expected enumeration, reading or parsing failures raise DialogReadError by default.
    With on_error, the callback receives the location and original cause immediately;
    returning continues with successful files, while raising aborts the read.
    Unknown modes raise ValueError before accessing the directory. Invalid
    encoding configuration and programming errors propagate unchanged.
    """
    stages = _stages(mode)
    try:
        is_directory = directory.is_dir()
        if not is_directory and not directory.exists():
            return {}
    except fs.read_errors(directory) as error:
        _handle_read_error(directory, error, on_error)
        return {}
    if not is_directory:
        raise NotADirectoryError(str(directory))
    files = iter_directory_files(directory, languages=languages, on_error=on_error)
    return _load_files(files, stages, encoding, languages, on_error, directory=directory)


def iter_lang_files[F: fs.ReadableFile](
    files: Iterable[F], *, languages: Collection[str] | None = None
) -> Iterator[tuple[str, F]]:
    """Identify supported files without reading their contents."""
    for path in files:
        lang = lang_from_filename(path.name)
        if lang is not None and (languages is None or lang in languages):
            yield lang, path


def iter_directory_files(
    directory: fs.ReadablePath,
    *,
    languages: Collection[str] | None = None,
    on_error: Callable[[DialogReadError], None] | None = None,
) -> Iterator[fs.ReadablePath]:
    """Skip directories and unsupported names before trying to read file data."""
    for _, path in iter_lang_files(_iter_entries(directory, on_error), languages=languages):
        try:
            is_file = path.is_file()
        except fs.read_errors(path) as error:
            _handle_read_error(path, error, on_error, directory=directory)
            continue
        if is_file:
            yield path


def read_definitions(
    files: Iterable[tuple[str, fs.ReadableFile]],
    encoding: str,
    *,
    on_error: Callable[[DialogReadError], None] | None = None,
    directory: fs.ReadablePath | None = None,
) -> dict[str, Dialog]:
    """Combine complete raw files, preserving override order within each language."""
    dialogs: dict[str, Dialog] = {}
    for lang, path in files:
        try:
            text = path.read_bytes().decode(encoding)
        except (UnicodeDecodeError,) + fs.read_errors(path) as error:
            _handle_read_error(path, error, on_error, directory=directory)
            continue
        try:
            parsed = _load_raw(text)
        except ValueError as error:
            _handle_read_error(path, error, on_error, directory=directory)
            continue
        if (entries := dialogs.get(lang)) is None:
            dialogs[lang] = parsed
        else:
            entries.update(parsed)
    return dialogs


def _load_files(
    files: Iterable[fs.ReadableFile],
    stages: Sequence[_Stage],
    encoding: str,
    languages: Collection[str] | None,
    on_error: Callable[[DialogReadError], None] | None,
    *,
    directory: fs.ReadablePath | None = None,
) -> dict[str, Dialog]:
    selected = iter_lang_files(files, languages=languages)
    dialogs = read_definitions(selected, encoding, on_error=on_error, directory=directory)
    for entries in dialogs.values():
        for stage in stages:
            stage(entries)
    return dialogs
