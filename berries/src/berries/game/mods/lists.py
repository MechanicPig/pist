"""Everest file lists use exact mod filenames, one per line."""

from codecs import BOM_UTF8
from io import StringIO
lazy from collections.abc import Iterable
lazy from pathlib import Path

from berries.file_io import BOM_CHAR

BLACKLIST_FILENAME = 'blacklist.txt'


def _entry(line: str) -> str:
    # Everest checks for a comment before trimming whitespace.
    return '' if line.startswith('#') else line.strip()


def read_list(path: Path) -> set[str] | None:
    """Return the filenames in the list, or None if the file does not exist."""
    try:
        with path.open(encoding='utf-8-sig') as file:
            return {entry for line in file if (entry := _entry(line))}
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as error:
        error.add_note(f'While reading Everest file list {path}.')
        raise


def _checked_filename(filename: str) -> str:
    if not filename or _entry(filename) != filename or '\n' in filename or '\r' in filename:
        raise ValueError(f'Cannot represent {filename!r} in an Everest list.')
    return filename


def render_list(filenames: Iterable[str], newline: str = '\n') -> str:
    lines = [_checked_filename(name) for name in filenames]
    lines.append('')
    return newline.join(lines)


def encode_list(text: str, *, bom: bool = False) -> bytes:
    # A leading U+FEFF in a filename would itself be consumed as the signature.
    return text.encode('utf-8-sig' if bom or text.startswith(BOM_CHAR) else 'utf-8')


def update_list(
    orig: bytes, *, add: str | Iterable[str] = (), remove: str | Iterable[str] = ()
) -> bytes:
    """Remove matching entries, then append missing filenames in input order.

    Preserve the UTF-8 BOM, comments and untouched lines of a blacklist or whitelist.
    """
    text = orig.decode('utf-8-sig')
    removed = {remove} if isinstance(remove, str) else set(remove)
    pending = dict.fromkeys((add,) if isinstance(add, str) else add)
    kept: list[str] = []
    # Match Everest's CR, LF and CRLF boundaries. splitlines() also splits filenames at U+2028.
    for line in StringIO(text, newline=''):
        if entry := _entry(line):
            if entry in removed:
                continue
            pending.pop(entry, None)
        kept.append(line)

    if pending:
        newline = next((end for end in ('\r\n', '\n', '\r') if end in text), '\n')
        if kept and not kept[-1].endswith(('\n', '\r')):
            kept.append(newline)
        for name in pending:
            kept.append(_checked_filename(name))
            kept.append(newline)
    return encode_list(''.join(kept), bom=orig.startswith(BOM_UTF8))
