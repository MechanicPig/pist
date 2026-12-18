"""Discover Mod packages, apply Everest selection and collect scan snapshots."""

import os
from collections.abc import Callable, Collection, Generator, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from enum import StrEnum
from itertools import chain
from logging import INFO, WARNING, getLogger
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile

from pydantic import BaseModel, Field

import berries.filesystem as fs
from berries.utils import format_error

from . import content, dialog, everest
from .maps import MapFilePath
from .mods import local as mods
from .mods.inventory import InstalledMod, ModInventory
from .mods.lists import BLACKLIST_FILENAME, read_list
from .mods.local import LocalMod

_LOGGER = getLogger(__name__)


class ScannedMod(InstalledMod, frozen=True):
    """Manifest plus discovered map paths, Collab ID and requested raw Dialog entries."""

    manifest: everest.Manifest = Field(min_length=1)
    collab_id: str | None = None
    dialogs: frozendict[str, dialog.FrozenDialog] = frozendict()
    map_files: tuple[MapFilePath, ...] = ()

    @property
    def primary_metadata(self) -> everest.ModMetadata:
        return self.manifest[0]

    @property
    def metadata_name(self) -> str:
        return self.primary_metadata.name


class ModScanStage(StrEnum):
    """The content operation associated with a scan diagnostic."""

    PACKAGE = 'package'
    MANIFEST = 'manifest'
    TEXT = 'text'
    DIALOG = 'dialog'
    MAPS = 'maps'
    ZIP_MEMBER = 'zip_member'
    COLLAB_ID = 'collab_id'


class ModScanError(Exception):
    """A package scan failure with its physical source, operation and original cause."""

    def __init__(
        self,
        path: Path,
        file_path: str,
        stage: ModScanStage,
        cause: Exception,
        *,
        disabled: bool = False,
    ) -> None:
        self.path = path
        self.file_path = file_path
        self.stage = stage
        self.cause = cause
        self.disabled = disabled
        super().__init__(f'{stage}: {path} / {file_path}: {format_error(cause)}')


class ModScanReport(BaseModel, frozen=True):
    """In-memory scan facts, exportable as JSON inventory but not a package reload format."""

    mods_dir: str
    disabled_filenames: tuple[str, ...]
    disabled_mod_names: tuple[str, ...] = ()
    mods: tuple[ScannedMod, ...]

    @property
    def enabled_mods(self) -> tuple[ScannedMod, ...]:
        """Return only selected packages, even when disabled content was also scanned."""
        disabled = set(self.disabled_filenames)
        return tuple(mod for mod in self.mods if mod.filename not in disabled)


@dataclass(frozen=True)
class ModScanProgress:
    """Scan progress, initially zero and then updated after each physical package."""

    completed: int
    total: int
    path: Path | None = None
    disabled: bool = False


class ModScanner:
    """Read Everest metadata, optionally limiting Dialog to the given language codes."""

    def __init__(
        self,
        game_dir: Path,
        *,
        whitelist_path: Path | None = None,
        temporary_blacklist_path: Path | None = None,
        whitelist_full_override: bool = False,
        dialog_languages: Collection[str] | None = None,
        on_error: Callable[[ModScanError], None] | None = None,
        on_path_notice: Callable[[Path, str, Literal['info', 'warning'], bool], None] | None = None,
        on_collab_id_notice: Callable[[Path, mods.CollabIDIssue, bool], None] | None = None,
    ) -> None:
        self._mods_dir = game_dir / mods.MODS_DIRNAME
        self._whitelist_path = whitelist_path
        self._temporary_blacklist_path = temporary_blacklist_path
        self._whitelist_full_override = whitelist_full_override
        self._dialog_languages = None if dialog_languages is None else frozenset(dialog_languages)
        self._on_error = on_error
        self._on_path_notice = on_path_notice
        self._on_collab_id_notice = on_collab_id_notice

    def scan(
        self,
        *,
        include_disabled: bool = False,
        read_disabled_metadata: bool = True,
        read_dialogs: bool = True,
        on_progress: Callable[[ModScanProgress], None] | None = None,
    ) -> ModScanReport:
        """Discover packages in Everest order and read their declared content.

        Disabled packages contribute filenames and, when read_disabled_metadata is true,
        manifest names. include_disabled reads their full content regardless of that
        flag. read_dialogs independently controls language reads.
        All modes use Everest's dummy
        identity for absent or invalid manifests. Parse failures warn by default,
        other failures raise. An on_error callback owns the diagnostic and can
        return to accept recovery or raise to abort.
        Progress callbacks run outside error handlers; their exceptions propagate unchanged.
        Ignored ZIP paths use on_path_notice(root, raw_path, severity, disabled).
        Empty or multiline IDs use on_collab_id_notice(root, issue, disabled).
        Notices default to standard logging. Handler exceptions propagate unchanged.
        """
        scanned_mods: list[ScannedMod] = []
        disabled_filenames: list[str] = []
        disabled_mod_names: set[str] = set()
        paths, _ = self._mod_paths()
        for pkg, enabled in self._packages(paths, on_progress):
            if not enabled:
                disabled_filenames.append(pkg.name)
            if enabled or include_disabled:
                mod = self.read_mod(
                    pkg,
                    read_dialogs=read_dialogs,
                    disabled=not enabled,
                )
                if mod is not None:
                    scanned_mods.append(mod)
                    if not enabled:
                        disabled_mod_names.update(mod.metadata_names)
            elif read_disabled_metadata:
                disabled_mod_names.update(self._read_metadata_names(pkg))
        return ModScanReport(
            mods_dir=str(self._mods_dir),
            disabled_filenames=tuple(disabled_filenames),
            disabled_mod_names=tuple(sorted(disabled_mod_names, key=str.casefold)),
            mods=tuple(scanned_mods),
        )

    def _packages(
        self, pkgs: list[Path], on_progress: Callable[[ModScanProgress], None] | None
    ) -> Iterator[tuple[Path, bool]]:
        blacklist = self._read_blacklist()
        temporary_blacklist = self._read_optional_list(self._temporary_blacklist_path)
        whitelist = self._read_optional_list(self._whitelist_path)
        if on_progress is not None:
            on_progress(ModScanProgress(0, len(pkgs)))
        for i, pkg in enumerate(pkgs, start=1):
            enabled = self._should_load(pkg.name, blacklist, temporary_blacklist, whitelist)
            yield pkg, enabled
            if on_progress is not None:
                on_progress(ModScanProgress(i, len(pkgs), pkg, not enabled))

    def scan_manifests(
        self, *, on_progress: Callable[[ModScanProgress], None] | None = None
    ) -> ModInventory:
        """Read the entire installation's manifests without crawling package content."""
        packages: list[InstalledMod] = []
        disabled: list[str] = []
        skipped: list[str] = []
        paths, occupied = self._mod_paths()
        for path, enabled in self._packages(paths, on_progress):
            package = self.read_installed_mod(path, disabled=not enabled)
            if package is None:
                skipped.append(path.name)
                continue
            packages.append(package)
            if not enabled:
                disabled.append(package.filename)
        return ModInventory(tuple(packages), tuple(disabled), tuple(skipped), occupied)

    def read_installed_mod(self, path: Path, *, disabled: bool = False) -> InstalledMod | None:
        """Read a single manifest and source kind without reading maps or Dialog."""
        mod = LocalMod(path)
        with self._open_package(mod, disabled=disabled) as root:
            if root is None:
                return None
            manifest = self._read_manifest(path, root, disabled=disabled)
            if manifest is None:
                return None
            return InstalledMod(mod=mod, manifest=manifest, is_archive=isinstance(root, fs.ZipPath))

    def _report_error(self, error: ModScanError) -> None:
        if self._on_error is not None:
            self._on_error(error)
        elif error.stage == ModScanStage.MANIFEST:
            _LOGGER.warning('Using dummy metadata for %s', format_error(error))
        else:
            raise error from error.cause

    def _mod_paths(self) -> tuple[list[Path], frozenset[str]]:
        """Discover packages in Everest order and all occupied names in the same scan."""
        if not self._mods_dir.is_dir():
            raise ValueError(f'Game Mods directory does not exist: {self._mods_dir!r}')
        zips: list[str] = []
        directories: list[str] = []
        occupied: set[str] = set()
        with os.scandir(self._mods_dir) as entries:
            for entry in entries:
                occupied.add(entry.name)
                if entry.name.endswith('.zip') and entry.is_file():
                    zips.append(entry.name)
                elif entry.name != 'Cache' and entry.is_dir():
                    directories.append(entry.name)
        paths = [self._mods_dir / name for name in chain(sorted(zips), sorted(directories))]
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
        blacklist: set[str],
        temporary_blacklist: set[str] | None,
        whitelist: set[str] | None,
    ) -> bool:
        """Return whether Everest's loader would load a package with these options."""
        is_blacklisted = filename in blacklist or (
            temporary_blacklist is not None and filename in temporary_blacklist
        )
        if self._whitelist_full_override:
            return filename in whitelist if whitelist is not None else not is_blacklisted
        return (whitelist is not None and filename in whitelist) or not is_blacklisted

    @contextmanager
    def _open_package(
        self, mod: LocalMod, *, disabled: bool
    ) -> Generator[fs.FileSystemPath | None]:
        """Report failures opening the package before handing it to the scanner."""
        with ExitStack() as stack:
            try:
                root = stack.enter_context(mod.open_root())
            except (content.BadContentEntry, OSError, BadZipFile) as error:
                self._report_error(
                    ModScanError(mod.path, '', ModScanStage.PACKAGE, error, disabled=disabled)
                )
                root = None
            yield root

    def read_mod(
        self,
        path: Path,
        *,
        read_dialogs: bool = True,
        disabled: bool = False,
    ) -> ScannedMod | None:
        """Read a package independently of selection.

        Missing or malformed manifests fall back to Everest's dummy metadata.
        A returning error callback permits skipping an unreadable package.
        """
        mod = LocalMod(path)
        with self._open_package(mod, disabled=disabled) as mod_path:
            if mod_path is None:
                return None
            self._report_invalid_paths(mod_path, disabled=disabled)
            manifest = self._read_manifest(path, mod_path, disabled=disabled)
            # An empty YAML sequence registers no modules, so Everest never
            # invokes the shared content crawl for this package.
            if not manifest:
                return None
            id_path = mods.find_collab_id(mod_path)
            collab_id = None
            if (
                id_path is not None
                and (text := self._read_text(path, id_path, disabled=disabled)) is not None
            ):
                notice = self._on_collab_id_notice
                collab_id = mods.parse_collab_id(
                    text,
                    source=path,
                    on_notice=None if notice is None else lambda kind: notice(path, kind, disabled),
                )
            map_files = self._read_map_paths(path, mod_path, disabled=disabled)
            dialogs = self._read_dialogs(path, mod_path, disabled=disabled) if read_dialogs else {}
            return ScannedMod.model_validate(
                {
                    'mod': mod,
                    'manifest': manifest,
                    'is_archive': isinstance(mod_path, fs.ZipPath),
                    'collab_id': collab_id,
                    'dialogs': dialogs,
                    'map_files': tuple(map_files),
                }
            )

    def _read_metadata_names(self, path: Path) -> tuple[str, ...]:
        with self._open_package(LocalMod(path), disabled=True) as mod_path:
            if mod_path is None:
                return ()
            self._report_invalid_paths(mod_path, disabled=True)
            manifest = self._read_manifest(path, mod_path, disabled=True)
            return tuple(metadata.name for metadata in manifest or ())

    def _read_manifest(
        self, path: Path, root: fs.FileSystemPath, *, disabled: bool
    ) -> everest.Manifest | None:
        """Only a failed read skips the package. Deserialization fails as a unit."""
        manifest_path = mods.find_manifest(root)
        archive = isinstance(root, fs.ZipPath)
        if manifest_path is None:
            return self._fallback_manifest(path, archive=archive)
        text = self._read_text(path, manifest_path, disabled=disabled)
        if text is None:
            return None
        if text:
            try:
                return mods.parse_manifest(text)
            except ValueError as error:
                self._report_error(
                    ModScanError(
                        path, manifest_path.name, ModScanStage.MANIFEST, error, disabled=disabled
                    )
                )
        return self._fallback_manifest(path, archive=archive)

    def _report_invalid_paths(
        self,
        root: fs.FileSystemPath,
        *,
        disabled: bool = False,
    ) -> None:
        """Report skipped paths separately from input failures requiring recovery."""
        if not isinstance(root, fs.ZipPath):
            return
        archive = root.fs.archive
        assert isinstance(archive, content.ContentZipFile)
        for member_path in archive.member_index.invalid_paths:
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
                self._on_path_notice(archive.root, member_path, severity, disabled)
            else:
                _LOGGER.log(
                    INFO if severity == 'info' else WARNING,
                    '%s / %s: ignored noncanonical ZIP path',
                    archive.root,
                    member_path,
                )

    @staticmethod
    def _fallback_manifest(path: Path, *, archive: bool) -> everest.Manifest:
        """Build the dummy metadata Everest uses after a manifest load failure."""
        prefix = '_zip_' if archive else '_dir_'
        name = path.stem if archive else path.name
        return (
            everest.ModMetadata(
                name=f'{prefix}{name}',
                version=everest.DUMMY_VERSION,
            ),
        )

    def _read_dialogs(
        self, source: Path, root: fs.FileSystemPath, *, disabled: bool = False
    ) -> dict[str, dialog.Dialog]:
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

        return dialog.load_files(
            content.iter_dialog_files(
                root, languages=self._dialog_languages, on_error=report_error
            ),
            encoding='utf-8-sig',
            mode='raw',
            on_error=report_error,
        )

    def _read_text(
        self, source: Path, path: fs.FileSystemPath, *, disabled: bool = False
    ) -> str | None:
        """Read one Mod text file, retaining decoding failures as scan diagnostics."""
        try:
            return path.read_text(encoding='utf-8-sig')
        except (UnicodeDecodeError,) + fs.read_errors(path) as error:
            self._report_error(
                ModScanError(source, path.name, ModScanStage.TEXT, error, disabled=disabled)
            )
            return None

    def _read_map_paths(
        self, source: Path, root: fs.FileSystemPath, *, disabled: bool
    ) -> list[content.ContentPath]:
        """Discover map files without parsing layouts, retaining any completed traversal."""

        def report_error(error: OSError) -> None:
            location = content.MAPS_DIR.as_posix()
            if isinstance(root, Path) and error.filename:
                failed = Path(error.filename)
                if failed.is_relative_to(root / content.MAPS_DIR):
                    location = failed.relative_to(root).as_posix()
            self._report_error(
                ModScanError(source, location, ModScanStage.MAPS, error, disabled=disabled)
            )

        return list(content.iter_map_files(root, on_error=report_error))
