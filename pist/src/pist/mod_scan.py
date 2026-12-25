"""Application policy for Mod scan diagnostics and map presentation order."""

import re
from itertools import chain
lazy from collections.abc import Callable, Collection, Iterable
lazy from pathlib import Path
lazy from typing import Literal, Self

from pydantic import BaseModel, ValidationError

from berries.game import campaigns
from berries.game.levels import parse_mod_name
from berries.game.mods import scanner as backend
from berries.game.mods.local import COLLAB_ID_FILENAME
from berries.utils import format_error
lazy from berries.game.content import ContentPath
lazy from berries.game.mods.dependencies import LoadingStrategy
lazy from berries.game.mods.local import CollabIDIssue

from .campaign_catalog import CatalogLoadResult
from .timing import timed

_NATURAL_PART_PATTERN = re.compile(r'(\d+)')


def map_sort_key(
    map_file: ContentPath,
) -> tuple[int, tuple[tuple[int, int | str], ...], int, str]:
    """Order display paths naturally, with A/B/C sides together and HeartSide last."""
    parsed = parse_mod_name(map_file.stem)
    order = parsed.order
    stem = parsed.name if order is None else f'{order}-{parsed.name}'
    base_path = f'{map_file.parent.as_posix()}/{stem}'
    natural_key = tuple(
        (0, int(part)) if part.isdecimal() else (1, part.casefold())
        for part in _NATURAL_PART_PATTERN.split(base_path)
    )
    return (
        int(parsed.name == 'ZZ-HeartSide'),
        natural_key,
        parsed.local_side,
        map_file.as_posix().casefold(),
    )


class ModScanDiagnostic(BaseModel, frozen=True, extra='forbid'):
    """One application-owned scan notice or continued-failure diagnostic."""

    mod_filename: str
    file_path: str
    message: str
    stage: backend.ModScanStage = backend.ModScanStage.OPEN
    disabled: bool = False
    severity: Literal['info', 'warning'] = 'warning'

    @classmethod
    def from_error(cls, error: backend.ModScanError) -> Self:
        """Render a callback failure without retaining its exception or open resources."""
        cause = error.cause
        detail = _validation_error_detail(cause) if isinstance(cause, ValidationError) else None
        warning = cls(
            mod_filename=error.mod_path.name,
            file_path=error.relpath,
            message=format_error(cause, message=detail),
            stage=error.stage,
            disabled=error.disabled,
        )
        message = format_error(error, message=warning_text(warning))
        return warning.model_copy(update={'message': message})


class ModScanReport(backend.ModScanReport, frozen=True):
    """Pist's exportable scan inventory plus application-collected diagnostics."""

    warnings: tuple[ModScanDiagnostic, ...] = ()
    infos: tuple[ModScanDiagnostic, ...] = ()

    @property
    def diagnostics(self) -> tuple[str, ...]:
        """Return source-qualified messages with their explicit severity."""
        return tuple(
            f'[{message.severity}] Mod 扫描 {message.mod_filename}/{message.file_path}：{message.message}'
            for message in chain(self.warnings, self.infos)
        )

    @timed
    def load_catalog(
        self,
        game_dir: Path,
        *,
        dialog_languages: Collection[str] | None = None,
        loading_strategy: LoadingStrategy | None = None,
    ) -> CatalogLoadResult:
        """Compose scan diagnostics with the catalog's own content-loading diagnostics."""
        messages = list(self.diagnostics)
        catalog = campaigns.CampaignCatalog.from_game_dir(
            game_dir,
            scan_report=self,
            loading_strategy=loading_strategy,
            dialog_languages=dialog_languages,
            on_error=lambda error: messages.append(format_error(error)),
        )
        if dialog_languages is not None:
            catalog.dialogs.preload(dialog_languages)
        return CatalogLoadResult.from_catalog(catalog, diagnostics=messages)


def _validation_error_detail(error: ValidationError) -> str:
    """Format boundary validation failures without Pydantic's developer metadata."""
    details: list[str] = []
    for issue in error.errors(include_url=False, include_context=False, include_input=False):
        location = '.'.join(str(part) for part in issue['loc'])
        message = issue['msg'].removeprefix('Value error, ')
        details.append(f'{location}: {message}' if location else message)
    return '; '.join(details)


def warning_text(warning: ModScanDiagnostic) -> str:
    """Render structured scan diagnostics for Pist's Chinese interface."""
    prefix = '禁用 Mod' if warning.disabled else 'Mod'
    match warning.stage:
        case backend.ModScanStage.MANIFEST:
            return f'{prefix} 元数据无效：{warning.message}'
        case backend.ModScanStage.ZIP_MEMBER:
            return f'{prefix} 包含无效成员路径，已忽略。'
        case backend.ModScanStage.DIALOG:
            return f'Dialog 读取失败：{warning.message}'
        case backend.ModScanStage.TEXT:
            return f'文本读取失败：{warning.message}'
        case _:
            return f'{prefix} 读取失败：{warning.message}'


class ModScanner:
    """Compose the game scanner with Pist's recover-and-report and sorting policy."""

    def __init__(
        self,
        game_dir: Path,
        *,
        whitelist_path: Path | None = None,
        temp_blacklist_path: Path | None = None,
        whitelist_full_override: bool = False,
        dialog_languages: Iterable[str] | None = None,
    ) -> None:
        self._scanner = backend.ModScanner(
            game_dir,
            whitelist_path=whitelist_path,
            temp_blacklist_path=temp_blacklist_path,
            whitelist_full_override=whitelist_full_override,
            dialog_languages=dialog_languages,
            on_error=self._collect_error,
            on_path_notice=self._collect_path_notice,
            on_collab_id_warning=self._collect_collab_id_warning,
        )
        self._warnings: list[ModScanDiagnostic] = []
        self._infos: list[ModScanDiagnostic] = []

    def _collect_error(self, error: backend.ModScanError) -> None:
        """Record one failure and allow the game reader to continue."""
        self._warnings.append(ModScanDiagnostic.from_error(error))

    def _collect_collab_id_warning(self, path: Path, issue: CollabIDIssue, disabled: bool) -> None:
        message = (
            'Collab ID 为空，已按未提供处理。'
            if issue == 'empty'
            else 'Collab ID 包含多行，已保留完整内容，可能无法匹配大厅。'
        )
        self._warnings.append(
            ModScanDiagnostic(
                mod_filename=path.name,
                file_path=COLLAB_ID_FILENAME,
                message=message,
                stage=backend.ModScanStage.COLLAB_ID,
                disabled=disabled,
            )
        )

    def _collect_path_notice(
        self, path: Path, file_path: str, severity: Literal['info', 'warning'], disabled: bool
    ) -> None:
        if '//' in file_path.replace('\\', '/'):
            message = '包含连续斜杠，可能造成游戏查询漂移；Pist 不支持此路径，已忽略。'
        elif severity == 'info':
            message = '包含 . 或 .. 路径段，按 Everest 规则忽略。'
        else:
            message = '包含不支持的成员路径，已忽略。'
        diagnostic = ModScanDiagnostic(
            mod_filename=path.name,
            file_path=file_path,
            message=message,
            stage=backend.ModScanStage.ZIP_MEMBER,
            severity=severity,
            disabled=disabled,
        )
        (self._infos if severity == 'info' else self._warnings).append(diagnostic)

    @timed
    def scan(
        self,
        *,
        read_disabled_metadata: bool = True,
        on_progress: Callable[[backend.ModScanProgress], None] | None = None,
    ) -> ModScanReport:
        """Read enabled mods and apply application-only ordering and messages."""
        self._warnings.clear()
        self._infos.clear()
        report = self._scanner.scan(
            read_disabled_metadata=read_disabled_metadata, on_progress=on_progress
        )
        mods: list[backend.ModSnapshot] = []
        for mod in report.mods:
            sorted_paths = tuple(sorted(mod.map_files, key=map_sort_key))
            mods.append(
                mod
                if sorted_paths == mod.map_files
                else mod.model_copy(update={'map_files': sorted_paths})
            )
        return ModScanReport(
            mods_dir=report.mods_dir,
            disabled_filenames=report.disabled_filenames,
            disabled_module_names=report.disabled_module_names,
            mods=tuple(mods),
            warnings=tuple(self._warnings),
            infos=tuple(self._infos),
        )
