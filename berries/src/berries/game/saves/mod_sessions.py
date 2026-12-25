"""Explicit native file operations for a slot's opaque Mod session group.

These functions do not load saves, select an active session, or write main or
Collab documents. Call them only when the associated active session is copied,
moved or discarded. I/O errors propagate; previous changes are not rolled back.
"""

import errno
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .paths import mod_session_path
lazy from .slot import SaveSlot


def clear_mod_sessions(slot: SaveSlot) -> None:
    """Delete the discovered group, leaving every other slot/file untouched."""
    for path in slot.mod_session_paths().values():
        path.unlink()


def _move_replace(source: Path, target: Path) -> None:
    # Windows rename refuses an existing target even on the same volume.
    try:
        source.replace(target)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        _copy_replace(source, target, preserve_metadata=True)
        source.unlink()


def _copy_replace(source: Path, target: Path, *, preserve_metadata: bool = False) -> None:
    with TemporaryDirectory(dir=target.parent) as directory:
        staged = Path(directory) / target.name
        if preserve_metadata:
            shutil.copy2(source, staged, follow_symlinks=False)
        else:
            shutil.copyfile(source, staged)
        staged.replace(target)


def _transfer(source: SaveSlot, target: SaveSlot, *, move: bool) -> None:
    # Same-slot replacement would otherwise delete or move its own inputs.
    # Compare directory identities, but do not add file locks or race protection.
    if source.number == target.number:
        try:
            same_directory = source.saves_dir.samefile(target.saves_dir)
        except FileNotFoundError:
            same_directory = False
        if same_directory:
            raise ValueError('Source and target Mod session slots must be distinct.')
    incoming = source.mod_session_paths()
    destinations = {
        name: mod_session_path(target.saves_dir, target.number, name) for name in incoming
    }
    target.saves_dir.mkdir(parents=True, exist_ok=True)
    previous = target.mod_session_paths()
    for name, path in incoming.items():
        destination = destinations[name]
        if destination.is_dir():
            raise IsADirectoryError(f'Expected a Mod session file: {destination!r}.')
        if move:
            _move_replace(path, destination)
        else:
            _copy_replace(path, destination)
    # Replace the complete group: an absent source module means the target must
    # not restore its stale session. Cleanup occurs after the incoming files.
    installed = set(destinations.values())
    for path in previous.values():
        if path not in installed:
            path.unlink()


def copy_mod_sessions(source: SaveSlot, target: SaveSlot) -> None:
    """Copy bytes and remove target-only files; leave source files unchanged.

    Replaces each target entry after copying its new bytes to a temporary file.
    Source metadata is not copied. No group transaction or backup is performed.
    A missing source directory raises; an existing empty group clears target.
    """
    _transfer(source, target, move=False)


def move_mod_sessions(source: SaveSlot, target: SaveSlot) -> None:
    """Move each file natively, then remove target-only files.

    Falls back to a metadata-preserving copy only across filesystems. A failure can
    leave some files moved and others at source; no rollback is attempted.
    """
    _transfer(source, target, move=True)
