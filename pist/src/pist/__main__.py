"""Command-line entry point for pist."""

import sys
from dataclasses import dataclass
from inspect import isawaitable
from pathlib import Path

# Help and argument errors exit before any command dependencies are needed.
lazy import asyncio
lazy import json
lazy from collections.abc import Sequence
lazy from datetime import UTC, datetime
lazy from getpass import getpass
lazy from typing import Annotated

from cyclopts import App, Parameter
lazy from aiohttp import ClientError
lazy from rich.progress import BarColumn, MofNCompleteColumn, Progress, TextColumn

lazy from berries.game.mods.scanner import ModScanProgress
lazy from berries.utils import format_error

from .paths import PIST_DIR
lazy from .credentials.store import CredentialStore
lazy from .logging_setup import configure_logging
lazy from .mod_scan import ModScanner, ModScanReport
lazy from .records.lock import record_writer_lock
lazy from .records.store import RecordStore, RecordSyncState
lazy from .records.sync import RecordSyncService
lazy from .saves import SaveProgressReader
lazy from .settings import PistSettings, SettingsStore
lazy from .smartsheet.client import TencentSmartSheetClient, extract_file_id
lazy from .smartsheet.models import MAX_PAGE_SIZE, InspectionReport
lazy from .smartsheet.report import field_coverage_report
lazy from .timing import Measurement
lazy from .ui.entities.audit import review_entity_audit
lazy from .ui.maps.browser import browse_maps
lazy from .ui.records.app import browse_records

INSPECT_DIR = PIST_DIR / 'inspect'
MOD_REPORT_DIR = PIST_DIR / 'mods'

type SettingValue = Path | str | None

# Cyclopts' default int conversion rounds fractional values, including record IDs.
type _Int = Annotated[int, Parameter(converter=lambda _, tokens: int(tokens[0].value))]


@dataclass(frozen=True)
class _GameOptions:
    game_dir: Path | None = None
    """Use this installation instead of the configured game directory."""
    whitelist: Path | None = None
    """Everest whitelist, relative to Mods unless absolute."""
    blacklist: Path | None = None
    """Temporary blacklist, relative to Mods unless absolute."""
    whitelist_full_override: bool = False
    """When a whitelist is supplied, load only the Mods it lists."""


type _Game = Annotated[_GameOptions, Parameter(name='*')]
_DEFAULT_GAME = _GameOptions()


def _group(parent: App, name: str, help_text: str) -> App:
    return parent.command(App(name=name, help=help_text, version_flags=()))


app = App(
    name='pist', version_flags=(), default_parameter=Parameter(negative=False), help_on_error=True
)
credentials = _group(app, 'credentials', 'Manage local application credentials.')
settings = _group(app, 'settings', 'Manage local presentation settings.')
game_dir_settings = _group(settings, 'game-dir', 'Default game directory.')
sheet_url_settings = _group(settings, 'smartsheet-url', 'Default Tencent Docs Smart Sheet URL.')
sheet = _group(app, 'sheet', 'Read Tencent Docs Smart Sheet metadata.')
records = _group(app, 'records', 'Manage saved local map records.')
mods = _group(app, 'mods', 'Inspect locally enabled Mods.')
maps = _group(app, 'maps', 'Browse maps available to the game.')
entities = _group(app, 'entities', 'Inspect and maintain entity rules.')


async def set_credentials(store: CredentialStore) -> None:
    client_id = (await asyncio.to_thread(input, 'Client ID: ')).strip()
    access_token = (await asyncio.to_thread(getpass, 'Access Token (input hidden): ')).strip()
    open_id = (await asyncio.to_thread(input, 'Open ID: ')).strip()
    if not client_id or not access_token or not open_id:
        raise ValueError('Client ID, Access Token, and Open ID cannot be empty.')
    await store.save_credentials(client_id, access_token, open_id)
    print('Tencent Docs credentials were saved to the configured system credential backend.')


def update_settings(store: SettingsStore, **changes: object) -> PistSettings:
    settings = PistSettings.model_validate({**store.load().model_dump(), **changes})
    store.save(settings)
    return settings


def set_dialog_lang(store: SettingsStore, lang: str) -> None:
    lang = lang.strip().casefold()
    if not lang:
        raise ValueError('A Dialog language code is required.')
    update_settings(store, dialog_lang=lang)
    print(f'Dialog language saved: {lang}')


def set_default_setting(store: SettingsStore, key: str, value: SettingValue) -> None:
    if key == 'game_dir' and isinstance(value, Path):
        value = value.expanduser().resolve()
    update_settings(store, **{key: value})
    action = 'cleared' if value is None else 'saved'
    print(f'Default {key} {action}.')


def default_game_dir(game_dir: Path | None, settings: PistSettings) -> Path:
    if game_dir is not None:
        return game_dir
    if settings.game_dir is not None:
        return settings.game_dir
    raise ValueError('Specify --game-dir or configure one with pist settings game-dir set.')


def default_sheet_source(source: str | None, settings: PistSettings) -> str:
    if source is not None:
        return source
    if settings.smartsheet_url is not None:
        return settings.smartsheet_url
    raise ValueError(
        'Specify a Smart Sheet URL or configure one with pist settings smartsheet-url set.'
    )


def inspection_summary(result: InspectionReport) -> dict[str, object]:
    summaries = [
        {
            'sheet_id': inspection.sheet.sheet_id,
            'title': inspection.sheet.title,
            'field_count': inspection.fields.total,
            'view_count': inspection.views.total,
            'record_count': inspection.records.total,
        }
        for inspection in result.sheets
    ]
    return {
        'file_id': result.file_id,
        'sheet_count': len(result.sheets),
        'sheets': summaries,
    }


async def inspect_sheet(
    store: CredentialStore,
    source: str,
    record_limit: int,
    output_dir: Path,
) -> None:
    if record_limit < 1 or record_limit > MAX_PAGE_SIZE:
        raise ValueError(f'--record-limit must be between 1 and {MAX_PAGE_SIZE}.')
    client = TencentSmartSheetClient(store)
    result = await client.inspect(extract_file_id(source), record_limit=record_limit)
    await asyncio.to_thread(output_dir.mkdir, parents=True, exist_ok=True)
    timestamp = datetime.now(tz=UTC).strftime('%Y%m%d-%H%M%SZ')
    output_path = output_dir / f'inspect-{timestamp}.json'
    await asyncio.to_thread(
        output_path.write_text, result.model_dump_json(indent=2), encoding='utf-8'
    )
    print(f'Raw UTF-8 inspection saved to: {output_path}')
    print(json.dumps(inspection_summary(result), ensure_ascii=False, indent=2))


async def sync_saved_record(store: CredentialStore, source: str, record_id: int) -> None:
    """Sync one exact local record, refusing unreviewed conflicts or ambiguous identity."""
    with record_writer_lock():
        async with TencentSmartSheetClient(store) as client:
            records = RecordStore()
            record = records.load(record_id)
            service = RecordSyncService(records, client, source)
            check = await service.check(record)
            if check.issues:
                raise ValueError('\n'.join(check.issues))
            if check.differences:
                titles = '、'.join(diff.title for diff in check.differences)
                raise ValueError(f'远端存在未确认的变化：{titles}。请在编辑界面核对，未执行写入。')
            result = await service.save(record, check)
            if not result.synced or records.sync_state(record_id) is not RecordSyncState.SYNCED:
                raise RuntimeError(
                    f'本地 ID {record_id} 仍待推送：{result.error or "本地数据已变化"}'
                )
            print(f'本地 ID {record_id} 已同步并确认。')


def create_sheet_report(input_path: Path, output_path: Path | None) -> Path:
    """Create a Markdown field-coverage report without accessing the network."""
    result = InspectionReport.model_validate_json(
        input_path.read_text(encoding='utf-8'), by_name=True
    )
    if output_path is None:
        output_path = input_path.with_name(f'{input_path.stem}-fields.md')
    output_path.write_text(field_coverage_report(result), encoding='utf-8')
    return output_path


def mod_scan_summary(result: ModScanReport) -> dict[str, object]:
    return {
        'mods_dir': result.mods_dir,
        'enabled_mod_count': len(result.mods),
        'disabled_candidate_count': len(result.disabled_filenames),
        'warning_count': len(result.warnings),
        'warnings': [warning.model_dump() for warning in result.warnings],
        'map_mod_count': sum(bool(mod.map_files) for mod in result.mods),
        'collab_mod_count': sum(mod.collab_id is not None for mod in result.mods),
        'sample': [
            {
                'metadata_name': mod.primary.name,
                'filename': mod.filename,
                'collab_id': mod.collab_id,
                'map_file_count': len(mod.map_files),
                'dialog_language_count': len(mod.dialogs),
            }
            for mod in result.mods[:10]
        ],
    }


def scan_mods(
    game_dir: Path,
    output_dir: Path,
    *,
    whitelist_path: Path | None,
    temp_blacklist_path: Path | None,
    whitelist_full_override: bool,
) -> None:
    result = ModScanner(
        game_dir,
        whitelist_path=whitelist_path,
        temp_blacklist_path=temp_blacklist_path,
        whitelist_full_override=whitelist_full_override,
    ).scan()
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(tz=UTC).strftime('%Y%m%d-%H%M%SZ')
    output_path = output_dir / f'mods-{timestamp}.json'
    output_path.write_text(result.model_dump_json(indent=2), encoding='utf-8')
    print(f'Raw UTF-8 Mod inventory saved to: {output_path}')
    print(json.dumps(mod_scan_summary(result), ensure_ascii=False, indent=2))


def latest_inspection_report() -> InspectionReport | None:
    """Load the newest valid local Sheet inspection, when one is available."""
    paths = sorted(INSPECT_DIR.glob('inspect-*.json'), reverse=True)
    if not paths:
        return None
    try:
        return InspectionReport.model_validate_json(
            paths[0].read_text(encoding='utf-8'), by_name=True
        )
    except (OSError, ValueError) as error:
        raise ValueError(f'Invalid latest Sheet inspection: {paths[0]!r}') from error


async def browse_game_maps(
    game_dir: Path,
    save_slot_number: int | None,
    *,
    settings: PistSettings,
    settings_store: SettingsStore,
    sheet_client: TencentSmartSheetClient,
    sheet_source: str | None,
    whitelist_path: Path | None,
    temp_blacklist_path: Path | None,
    whitelist_full_override: bool,
) -> None:
    dialog_languages = {settings.dialog_lang, 'en'}
    scanner = ModScanner(
        game_dir,
        whitelist_path=whitelist_path,
        temp_blacklist_path=temp_blacklist_path,
        whitelist_full_override=whitelist_full_override,
        dialog_languages=dialog_languages,
    )
    with Progress(
        TextColumn('[progress.description]{task.description}'),
        BarColumn(),
        MofNCompleteColumn(),
        TextColumn('{task.fields[filename]}'),
        transient=True,
    ) as startup_progress:
        scan_task_id = startup_progress.add_task('正在扫描 Mod', total=None, filename='')

        def update_progress(progress: ModScanProgress) -> None:
            startup_progress.update(
                scan_task_id,
                completed=progress.completed,
                total=progress.total,
                filename='' if progress.path is None else progress.path.name,
                description='已跳过禁用 Mod' if progress.disabled else '正在扫描 Mod',
            )

        result = scanner.scan(read_disabled_metadata=False, on_progress=update_progress)
    catalog_result = result.load_catalog(game_dir, dialog_languages=dialog_languages)
    save_reader = SaveProgressReader.from_game_dir(game_dir)
    if save_slot_number is None:
        save_slot_number = next(iter(save_reader.available_numbers()), None)
    save_slot = None if save_slot_number is None else save_reader.load(save_slot_number)
    await browse_maps(
        catalog_result.catalog,
        diagnostics=catalog_result.diagnostics,
        settings=settings,
        settings_store=settings_store,
        save_reader=save_reader,
        save_slot=save_slot,
        inspection_report=latest_inspection_report(),
        sheet_client=sheet_client if sheet_source is not None else None,
        sheet_source=sheet_source,
    )


@credentials.command(name='set')
async def save_credentials() -> None:
    """Store direct Tencent Docs credentials securely."""
    await set_credentials(CredentialStore())


@settings.command(name='show')
def show_settings() -> None:
    """Print current local settings."""
    print(SettingsStore().load().model_dump_json(indent=2))


@settings.command
def dialog_lang(lang: str, /) -> None:
    """Set the Dialog language (e.g. zh-cn or en), with English fallback."""
    set_dialog_lang(SettingsStore(), lang)


@game_dir_settings.command(name='set')
def set_game_dir(directory: Path, /) -> None:
    """Set the default game directory."""
    set_default_setting(SettingsStore(), 'game_dir', directory)


@game_dir_settings.command(name='clear')
def clear_game_dir() -> None:
    """Clear the default game directory."""
    set_default_setting(SettingsStore(), 'game_dir', None)


@sheet_url_settings.command(name='set')
def set_sheet_url(url: str, /) -> None:
    """Set the default Smart Sheet URL."""
    set_default_setting(SettingsStore(), 'smartsheet_url', url)


@sheet_url_settings.command(name='clear')
def clear_sheet_url() -> None:
    """Clear the default Smart Sheet URL."""
    set_default_setting(SettingsStore(), 'smartsheet_url', None)


@sheet.command(name='inspect')
async def sheet_inspect(
    source: str | None = None, /, *, record_limit: _Int = 3, output_dir: Path | None = None
) -> None:
    """Save raw sheet metadata and print a short summary.

    Args:
        source: Smart Sheet URL or file ID.
        record_limit: Sample records per sub-sheet.
        output_dir: Directory for UTF-8 raw inspection JSON, defaults to the inspect directory.
    """
    await inspect_sheet(
        CredentialStore(),
        default_sheet_source(source, SettingsStore().load()),
        record_limit,
        output_dir or INSPECT_DIR,
    )


@sheet.command(name='report')
def sheet_report(input_path: Path, /, *, output_path: Path | None = None) -> None:
    """Write a Markdown field-coverage report beside the inspection JSON by default."""
    path = create_sheet_report(input_path, output_path)
    print(f'Field-coverage report saved to: {path}')


@records.command(name='browse')
async def records_browse() -> None:
    """Browse and edit local history without game files."""
    store = SettingsStore()
    source = store.load().smartsheet_url
    await browse_records(
        settings_store=store,
        client=TencentSmartSheetClient(CredentialStore()) if source is not None else None,
        source=source,
    )


@records.command(name='sync')
async def records_sync(record_id: _Int, /, *, sheet_source: str | None = None) -> None:
    """Synchronize one saved local record to the main table.

    Args:
        record_id: Internal local record ID, not the formal record number.
        sheet_source: Smart Sheet URL or file ID, defaults to settings.
    """
    await sync_saved_record(
        CredentialStore(), default_sheet_source(sheet_source, SettingsStore().load()), record_id
    )


@mods.command(name='scan')
def mods_scan(*, game: _Game = _DEFAULT_GAME, output_dir: Path | None = None) -> None:
    """Save enabled Mods as JSON in the application's mods directory by default."""
    scan_mods(
        default_game_dir(game.game_dir, SettingsStore().load()),
        output_dir or MOD_REPORT_DIR,
        whitelist_path=game.whitelist,
        temp_blacklist_path=game.blacklist,
        whitelist_full_override=game.whitelist_full_override,
    )


@maps.command(name='browse')
async def maps_browse(*, game: _Game = _DEFAULT_GAME, save_slot: _Int | None = None) -> None:
    """Browse active maps with stats from the selected or first available save slot."""
    store = SettingsStore()
    config = store.load()
    await browse_game_maps(
        default_game_dir(game.game_dir, config),
        save_slot,
        settings=config,
        settings_store=store,
        sheet_client=TencentSmartSheetClient(CredentialStore()),
        sheet_source=config.smartsheet_url,
        whitelist_path=game.whitelist,
        temp_blacklist_path=game.blacklist,
        whitelist_full_override=game.whitelist_full_override,
    )


@entities.command(name='audit')
async def entities_audit(
    input_path: Path | None = None, /, *, game_dir: Path | None = None
) -> None:
    """Review entity audit evidence.

    Args:
        input_path: Optional JSON entity audit report, defaults to the latest import.
        game_dir: Game installation directory for map progress sort.
    """
    directory = game_dir or SettingsStore().load().game_dir
    await review_entity_audit(
        input_path,
        save_reader=SaveProgressReader.from_game_dir(directory) if directory is not None else None,
        game_dir=directory,
    )


def main(argv: Sequence[str] | None = None) -> None:
    tokens = sys.argv[1:] if argv is None else argv
    command, bound, _ = app.parse_args(tokens)
    if command == app.help_print:
        if not any(flag in tokens for flag in app.help_flags):
            app.help_print(tokens, console=app.error_console)
            raise SystemExit(2)
        command(*bound.args, **bound.kwargs)
        return
    configure_logging()
    try:
        with Measurement('pist.command', command=tokens[0]):
            result = command(*bound.args, **bound.kwargs)
            if isawaitable(result):
                asyncio.run(result)
    except (ClientError, OSError, RuntimeError, ValueError) as error:
        print(f'Error: {format_error(error)}', file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == '__main__':
    main()
