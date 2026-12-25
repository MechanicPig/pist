"""Discover mods, apply Everest selection and collect scan snapshots."""

import os
from dataclasses import dataclass
from enum import StrEnum, auto
from functools import cached_property
from itertools import chain
from logging import INFO, WARNING, getLogger
from pathlib import Path
from zipfile import BadZipFile
lazy from collections.abc import Callable, Iterable, Iterator, Sequence, Set as AbstractSet
lazy from typing import Literal

from pydantic import BaseModel, Field

import berries.filesystem as fs
from berries.game import content
from berries.game.version import DUMMY_VERSION
from berries.utils import format_error
lazy from berries.game import dialog
lazy from berries.game.maps import MapFilePath

from .inventory import ModInfo, ModInventory, select_enabled_mods
from .lists import BLACKLIST_FILENAME, read_list
from .local import LocalMod
from .manifest import ModuleMeta
from .paths import mods_dir, resolve_mod_path
lazy from .local import CollabIDIssue, ModReader
lazy from .manifest import Manifest
lazy from .selection import ModSelection

_LOGGER = getLogger(__name__)


class ModSnapshot(ModInfo, frozen=True):
    """Manifest plus discovered map paths, Collab ID and requested raw Dialog entries."""

    manifest: Manifest = Field(min_length=1)
    collab_id: str | None = None
    dialogs: frozendict[str, dialog.FrozenDialog] = frozendict()
    map_files: tuple[MapFilePath, ...] = ()

    @property
    def primary(self) -> ModuleMeta:
        return self.manifest[0]


class ModScanStage(StrEnum):
    """The content operation associated with a scan diagnostic."""

    OPEN = auto()
    MANIFEST = auto()
    TEXT = auto()
    DIALOG = auto()
    MAPS = auto()
    ZIP_MEMBER = auto()
    COLLAB_ID = auto()


class ModScanError(Exception):
    """A scan failure in the ZIP or directory at `mod_path`.

    `relpath` is relative to the mod root and empty if opening the mod failed.
    """

    def __init__(
        self,
        mod_path: Path,
        relpath: str,
        stage: ModScanStage,
        cause: Exception,
        *,
        disabled: bool = False,
    ) -> None:
        self.mod_path = mod_path
        self.relpath = relpath
        self.stage = stage
        self.cause = cause
        self.disabled = disabled
        super().__init__(f'{stage}: {mod_path} / {relpath}: {format_error(cause)}')


class ModScanReport(BaseModel, frozen=True):
    """A scan snapshot for JSON export. It does not reopen mods on disk."""

    mods_dir: str
    disabled_filenames: tuple[str, ...]
    disabled_module_names: tuple[str, ...] = ()
    mods: tuple[ModSnapshot, ...]

    @property
    def enabled_mods(self) -> list[ModSnapshot]:
        """Return only selected mods, even when disabled content was also scanned."""
        return select_enabled_mods(self.mods, self.disabled_filenames)


@dataclass(frozen=True)
class ModScanProgress:
    """Scan progress, initially zero and then updated after each mod."""

    completed: int
    total: int
    path: Path | None = None
    disabled: bool = False


class ModScanner:
    """Read individual mods, or supply a game directory to scan an installation."""

    def __init__(
        self,
        game_dir: Path | None = None,
        *,
        whitelist_path: Path | None = None,
        temp_blacklist_path: Path | None = None,
        whitelist_full_override: bool = False,
        dialog_languages: Iterable[str] | None = None,
        on_error: Callable[[ModScanError], None] | None = None,
        on_path_notice: Callable[[Path, str, Literal['info', 'warning'], bool], None] | None = None,
        on_collab_id_warning: Callable[[Path, CollabIDIssue, bool], None] | None = None,
    ) -> None:
        self._game_dir = game_dir
        self._whitelist_path = whitelist_path
        self._temp_blacklist_path = temp_blacklist_path
        self._whitelist_full_override = whitelist_full_override
        self._dialog_languages = None if dialog_languages is None else frozenset(dialog_languages)
        self._on_error = on_error
        self._on_path_notice = on_path_notice
        self._on_collab_id_warning = on_collab_id_warning

    @cached_property
    def _mods_dir(self) -> Path:
        if self._game_dir is None:
            raise ValueError('Scanning an installation requires a game directory.')
        return mods_dir(self._game_dir)

    def scan(
        self,
        *,
        selection: ModSelection | None = None,
        include_disabled: bool = False,
        read_disabled_metadata: bool = True,
        read_dialogs: bool = True,
        on_progress: Callable[[ModScanProgress], None] | None = None,
    ) -> ModScanReport:
        """Discover mods in Everest order and read their declared content.

        A selection replaces all on-disk lists for this call. Only its enabled
        files are selected, even if new mods have since appeared on disk.
        Disabled mods contribute filenames and, when read_disabled_metadata is true,
        module names. include_disabled reads their full content regardless of that
        flag. read_dialogs independently controls language reads.
        All modes use Everest's dummy
        identity for absent or invalid manifests. Parse failures warn by default,
        other failures raise. An on_error callback owns the diagnostic and can
        return to accept recovery or raise to abort.
        Progress callbacks run outside error handlers; their exceptions propagate unchanged.
        Ignored ZIP paths use on_path_notice(root, raw_path, severity, disabled).
        Empty or multiline IDs use on_collab_id_warning(root, issue, disabled).
        Both default to standard logging. Handler exceptions propagate unchanged.
        """
        snapshots: list[ModSnapshot] = []
        disabled_filenames: list[str] = []
        disabled_module_names: set[str] = set()
        paths, _ = self._mod_paths()
        for path, enabled in self._iter_mod_paths(paths, selection, on_progress):
            if not enabled:
                disabled_filenames.append(path.name)
            if enabled or include_disabled:
                snapshot = self.read_mod_snapshot(
                    path,
                    read_dialogs=read_dialogs,
                    disabled=not enabled,
                )
                if snapshot is not None:
                    snapshots.append(snapshot)
                    if not enabled:
                        disabled_module_names.update(snapshot.module_names)
            elif read_disabled_metadata:
                disabled_module_names.update(self._read_module_names(path))
        return ModScanReport(
            mods_dir=str(self._mods_dir),
            disabled_filenames=tuple(disabled_filenames),
            disabled_module_names=tuple(sorted(disabled_module_names, key=str.casefold)),
            mods=tuple(snapshots),
        )

    def _enabled_filenames(
        self, paths: Sequence[Path], selection: ModSelection | None
    ) -> set[str] | frozenset[str]:
        if selection is not None:
            enabled = selection.enabled_set
            if not enabled.isdisjoint(selection.disabled_set):
                raise ValueError('Selection enables and disables the same file.')
            if missing := enabled.difference(path.name for path in paths):
                raise ValueError(f'Selected Mod files not found: {sorted(missing)}')
            return enabled
        blacklist = self._read_blacklist()
        temp_blacklist = self._read_optional_list(self._temp_blacklist_path)
        whitelist = self._read_optional_list(self._whitelist_path)
        return {
            path.name
            for path in paths
            if self._should_load(path.name, blacklist, temp_blacklist, whitelist)
        }

    def _iter_mod_paths(
        self,
        paths: Sequence[Path],
        selection: ModSelection | None,
        on_progress: Callable[[ModScanProgress], None] | None,
    ) -> Iterator[tuple[Path, bool]]:
        selected = self._enabled_filenames(paths, selection)
        if on_progress is not None:
            on_progress(ModScanProgress(0, len(paths)))
        for i, path in enumerate(paths, start=1):
            enabled = path.name in selected
            yield path, enabled
            if on_progress is not None:
                on_progress(ModScanProgress(i, len(paths), path, not enabled))

    def scan_manifests(
        self,
        *,
        selection: ModSelection | None = None,
        on_progress: Callable[[ModScanProgress], None] | None = None,
    ) -> ModInventory:
        """Read all manifests, optionally replacing the on-disk activation lists."""
        mods: list[ModInfo] = []
        disabled: list[str] = []
        skipped: list[str] = []
        paths, occupied = self._mod_paths()
        for path, enabled in self._iter_mod_paths(paths, selection, on_progress):
            mod = self.read_mod_info(path, disabled=not enabled)
            if mod is None:
                skipped.append(path.name)
                continue
            mods.append(mod)
            if not enabled:
                disabled.append(mod.filename)
        return ModInventory(tuple(mods), tuple(disabled), tuple(skipped), occupied)

    def read_mod_info(self, path: Path, *, disabled: bool = False) -> ModInfo | None:
        """Read a single manifest and source kind without reading maps or Dialog."""
        if (reader := self._open_mod(path, disabled=disabled)) is None:
            return None
        with reader:
            return self._mod_info(reader, disabled=disabled)

    def _mod_info(self, reader: ModReader, *, disabled: bool) -> ModInfo | None:
        manifest = self._read_manifest(reader, disabled=disabled)
        if manifest is None:
            return None
        return ModInfo(mod=reader.source, manifest=manifest, is_archive=reader.is_archive)

    def iter_mod_data[T](
        self,
        read: Callable[[ModReader], T],
        *,
        selection: ModSelection | None = None,
        include_disabled: bool = False,
    ) -> Iterator[tuple[ModInfo, bool, T]]:
        """Yield each manifest, enabled flag and requested data in discovery order.

        read borrows the reader already open for the manifest. Return detached
        data, since the reader closes before each yield. Reader callback errors
        propagate unchanged.
        """
        paths, _ = self._mod_paths()
        for path, enabled in self._iter_mod_paths(paths, selection, None):
            if not enabled and not include_disabled:
                continue
            if (reader := self._open_mod(path, disabled=not enabled)) is None:
                continue
            with reader:
                self._report_invalid_paths(reader, disabled=not enabled)
                info = self._mod_info(reader, disabled=not enabled)
                if info is None:
                    continue
                data = read(reader)
            yield info, enabled, data

    def _report_error(self, error: ModScanError) -> None:
        if self._on_error is not None:
            self._on_error(error)
        elif error.stage == ModScanStage.MANIFEST:
            _LOGGER.warning('Using dummy metadata for %s', format_error(error))
        else:
            raise error from error.cause

    def _mod_paths(self) -> tuple[list[Path], frozenset[str]]:
        """Discover mods in Everest order and all occupied names in the same scan."""
        if not self._mods_dir.is_dir():
            raise ValueError(f'Game Mods directory does not exist: {self._mods_dir!r}')
        zips: list[str] = []
        dirs: list[str] = []
        occupied: set[str] = set()
        with os.scandir(self._mods_dir) as entries:
            for entry in entries:
                occupied.add(entry.name)
                if entry.name.endswith('.zip') and entry.is_file():
                    zips.append(entry.name)
                elif entry.name != 'Cache' and entry.is_dir():
                    dirs.append(entry.name)
        paths = [self._mods_dir / name for name in chain(sorted(zips), sorted(dirs))]
        return paths, frozenset(occupied)

    def _read_blacklist(self) -> set[str]:
        return read_list(self._mods_dir / BLACKLIST_FILENAME) or set()

    def _read_optional_list(self, path: Path | None) -> set[str] | None:
        if path is None:
            return None
        return read_list(path if path.is_absolute() else self._mods_dir / path)

    def _should_load(
        self,
        filename: str,
        blacklist: AbstractSet[str],
        temp_blacklist: AbstractSet[str] | None,
        whitelist: AbstractSet[str] | None,
    ) -> bool:
        """Return whether Everest's loader would load a mod with these options."""
        if self._whitelist_full_override and whitelist is not None:
            return filename in whitelist
        is_blacklisted = filename in blacklist or filename in (temp_blacklist or ())
        return filename in (whitelist or ()) or not is_blacklisted

    def _open_mod(self, path: Path, *, disabled: bool) -> ModReader | None:
        """Report failures opening the mod before handing it to the scanner."""
        try:
            return LocalMod(resolve_mod_path(path)).open()
        except (content.BadContentEntry, OSError, BadZipFile) as error:
            self._report_error(ModScanError(path, '', ModScanStage.OPEN, error, disabled=disabled))
            return None

    def read_mod_snapshot(
        self,
        path: Path,
        *,
        read_dialogs: bool = True,
        disabled: bool = False,
    ) -> ModSnapshot | None:
        """Read one content snapshot independently of the current selection.

        Missing or malformed manifests fall back to Everest's dummy metadata.
        An empty manifest sequence has no content snapshot.
        A returning error callback permits skipping an unreadable mod.
        """
        if (reader := self._open_mod(path, disabled=disabled)) is None:
            return None
        with reader:
            self._report_invalid_paths(reader, disabled=disabled)
            manifest = self._read_manifest(reader, disabled=disabled)
            # An empty YAML sequence registers no modules, so Everest never
            # invokes the shared content crawl for this mod.
            if not manifest:
                return None
            warning = self._on_collab_id_warning
            collab_id = reader.read_collab_id(
                on_warning=None
                if warning is None
                else lambda issue: warning(path, issue, disabled),
                on_error=lambda name, error: self._report_error(
                    ModScanError(path, name, ModScanStage.TEXT, error, disabled=disabled)
                ),
            )
            map_files = self._read_map_paths(reader, disabled=disabled)
            dialogs = self._read_dialogs(reader, disabled=disabled) if read_dialogs else {}
            return ModSnapshot.model_validate(
                {
                    'mod': reader.source,
                    'manifest': manifest,
                    'is_archive': reader.is_archive,
                    'collab_id': collab_id,
                    'dialogs': dialogs,
                    'map_files': map_files,
                }
            )

    def _read_module_names(self, path: Path) -> list[str]:
        if (reader := self._open_mod(path, disabled=True)) is None:
            return []
        with reader:
            self._report_invalid_paths(reader, disabled=True)
            manifest = self._read_manifest(reader, disabled=True)
            return [metadata.name for metadata in manifest or ()]

    def _read_manifest(self, reader: ModReader, *, disabled: bool) -> Manifest | None:
        """Only a failed read skips the mod. Deserialization fails as a unit."""
        path = reader.source.path
        unreadable = False

        def report_error(name: str, error: Exception) -> None:
            nonlocal unreadable
            unreadable = isinstance(error, UnicodeDecodeError) or not isinstance(error, ValueError)
            stage = ModScanStage.TEXT if unreadable else ModScanStage.MANIFEST
            self._report_error(ModScanError(path, name, stage, error, disabled=disabled))

        manifest = reader.read_manifest(on_error=report_error)
        if manifest is None and not unreadable:
            return self._fallback_manifest(path, archive=reader.is_archive)
        return manifest

    def _report_invalid_paths(
        self,
        reader: ModReader,
        *,
        disabled: bool = False,
    ) -> None:
        """Report skipped paths separately from input failures requiring recovery."""
        root = reader.root
        if not isinstance(root, fs.ZipPath):
            return
        for member_path in root.fs.invalid_paths:
            virtual = member_path.replace('\\', '/')
            parts = virtual.split('/')
            if any(part.startswith('.') and part not in {'.', '..'} for part in parts):
                continue
            severity: Literal['info', 'warning'] = (
                'info'
                if '//' not in virtual and any(part in {'.', '..'} for part in parts)
                else 'warning'
            )
            if self._on_path_notice is not None:
                self._on_path_notice(reader.source.path, member_path, severity, disabled)
            else:
                _LOGGER.log(
                    INFO if severity == 'info' else WARNING,
                    '%s / %s: ignored noncanonical ZIP path',
                    reader.source.path,
                    member_path,
                )

    @staticmethod
    def _fallback_manifest(path: Path, *, archive: bool) -> Manifest:
        """Build the dummy metadata Everest uses after a manifest load failure."""
        prefix = '_zip_' if archive else '_dir_'
        name = path.stem if archive else path.name
        return (
            ModuleMeta(
                name=f'{prefix}{name}',
                version=DUMMY_VERSION,
            ),
        )

    def _read_dialogs(self, reader: ModReader, *, disabled: bool) -> dict[str, dialog.Dialog]:
        source = reader.source.path

        def report_error(error: dialog.DialogReadError) -> None:
            relative = (
                error.path.inner
                if isinstance(error.path, fs.CompositePath)
                else error.path.relative_to(source)
            )
            self._report_error(
                ModScanError(
                    source,
                    relative.as_posix(),
                    ModScanStage.DIALOG,
                    error.cause,
                    disabled=disabled,
                )
            )

        return reader.read_dialogs(languages=self._dialog_languages, on_error=report_error)

    def _read_map_paths(
        self, reader: ModReader, *, disabled: bool
    ) -> tuple[content.ContentPath, ...]:
        """Discover map files without parsing layouts, retaining any completed traversal."""
        source = reader.source.path

        def report_error(error: OSError) -> None:
            location = content.MAPS_DIR.as_posix()
            if not reader.is_archive and error.filename:
                failed = Path(error.filename)
                if failed.is_relative_to(source / content.MAPS_DIR):
                    location = failed.relative_to(source).as_posix()
            self._report_error(
                ModScanError(source, location, ModScanStage.MAPS, error, disabled=disabled)
            )

        return tuple(reader.iter_map_files(on_error=report_error))
