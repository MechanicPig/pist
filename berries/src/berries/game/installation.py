"""High-level, read-only access to one Celeste installation."""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
lazy from collections.abc import Callable

lazy from berries.types import StrPath

from .assemblies import AssemblyInfo
from .content import CONTENT_DIRNAME
from .mods.paths import mod_loader_data_dir, mods_dir
from .mods.scanner import ModScanner
from .saves.directory import SavesDir
from .vanilla import VanillaContent
lazy from .mods.scanner import ModScanError, ModScanProgress, ModScanReport
lazy from .mods.selection import ModSelection
lazy from .version import Version


@dataclass(frozen=True)
class ModLoaderInstallation:
    """A detected loader, with DUMMY_VERSION if the version could not be extracted."""

    game_dir: Path
    version: Version

    @property
    def data_dir(self) -> Path:
        return mod_loader_data_dir(self.game_dir)

    @property
    def mods_dir(self) -> Path:
        return mods_dir(self.game_dir)

    def scan_mods(
        self,
        *,
        selection: ModSelection | None = None,
        include_disabled: bool = False,
        read_disabled_metadata: bool = True,
        read_dialogs: bool = True,
        on_error: Callable[[ModScanError], None] | None = None,
        on_progress: Callable[[ModScanProgress], None] | None = None,
    ) -> ModScanReport:
        """Scan mods with explicit content scope and caller-controlled callbacks."""
        return ModScanner(self.game_dir, on_error=on_error).scan(
            selection=selection,
            include_disabled=include_disabled,
            read_disabled_metadata=read_disabled_metadata,
            read_dialogs=read_dialogs,
            on_progress=on_progress,
        )


class GameInstallation:
    """Read a Celeste installation, inspecting its assemblies once on first use.

    Reopen after changing the game or loader.
    """

    def __init__(self, game_dir: StrPath) -> None:
        self._game_dir = Path(game_dir)
        self._vanilla = VanillaContent(self._game_dir / CONTENT_DIRNAME)

    @property
    def game_dir(self) -> Path:
        return self._game_dir

    @cached_property
    def assembly_info(self) -> AssemblyInfo | None:
        """Cache the detection result, including absence in an offline content tree."""
        return AssemblyInfo.from_game_dir(self.game_dir)

    @property
    def version(self) -> Version | None:
        """None without a game assembly, DUMMY_VERSION if its version is unknown."""
        info = self.assembly_info
        return info.game_version if info is not None else None

    @property
    def mod_loader(self) -> ModLoaderInstallation | None:
        info = self.assembly_info
        if info is None or info.mod_loader_version is None:
            return None
        return ModLoaderInstallation(self.game_dir, info.mod_loader_version)

    @property
    def vanilla(self) -> VanillaContent:
        return self._vanilla

    def saves(self) -> SavesDir:
        """Locate the save directory without loading or restoring any files."""
        return SavesDir.from_game_dir(self.game_dir)
