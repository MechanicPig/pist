"""Everest file lists use exact package filenames, one per line."""

from codecs import BOM_UTF8
from collections.abc import Iterable
from io import StringIO
from pathlib import Path

from .plans import ModChanges

BLACKLIST_FILENAME = 'blacklist.txt'


def _entry(line: str) -> str:
    return '' if line.startswith('#') else line.strip()


def read_list(path: Path) -> set[str] | None:
    try:
        with path.open(encoding='utf-8-sig') as file:
            return {_entry(line) for line in file}
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as error:
        error.add_note(f'While reading Everest file list {path}.')
        raise


def render_list(filenames: Iterable[str], newline: str = '\n') -> str:
    lines: list[str] = []
    for filename in filenames:
        if not filename or _entry(filename) != filename or '\n' in filename or '\r' in filename:
            raise ValueError(f'Cannot represent {filename!r} in an Everest list.')
        lines.append(filename + newline)
    return ''.join(lines)


def encode_list(text: str, *, bom: bool = False) -> bytes:
    # A leading U+FEFF in a filename would itself be consumed as the signature.
    return text.encode('utf-8-sig' if bom or text.startswith('\ufeff') else 'utf-8')


def apply_blacklist_changes(original: bytes, changes: ModChanges) -> bytes:
    """Edit only the requested entries and preserve the UTF-8 BOM and existing lines."""
    text = original.decode('utf-8-sig')
    remove = set(changes.to_enable)
    kept: list[str] = []
    existing: set[str] = set()
    for line in StringIO(text, newline=''):
        entry = _entry(line)
        if entry not in remove:
            kept.append(line)
            existing.add(entry)

    newline = next((end for end in ('\r\n', '\n', '\r') if end in text), '\n')
    extra = render_list((name for name in changes.to_disable if name not in existing), newline)
    if extra and kept and not kept[-1].endswith(('\n', '\r')):
        kept.append(newline)
    return encode_list(''.join(kept) + extra, bom=original.startswith(BOM_UTF8))
