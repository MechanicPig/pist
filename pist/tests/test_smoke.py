import asyncio
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from berries.game.campaigns import CampaignCatalog
from berries.game.maps import ModMap
from pist import __doc__
from pist import __main__ as cli
from pist.__main__ import build_parser
from pist.credentials.store import TencentDocsCredentials
from pist.settings import PistSettings, SettingsStore
from pist.smartsheet.client import TencentSmartSheetClient, extract_file_id
from pist.smartsheet.models import FieldsResult, TencentApiResp
from test_support.save_docs import normal_save_xml


@pytest.mark.parametrize(('existing_slot', 'lang'), [(None, 'en'), (1, 'ja')])
def test_map_browse_cli_injects_completed_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing_slot: int | None, lang: str
) -> None:
    monkeypatch.setenv('EVEREST_SAVEPATH', str(tmp_path))
    mod_dir = tmp_path / 'Mods' / 'Example'
    maps_dir = mod_dir / 'Maps' / 'Example'
    maps_dir.mkdir(parents=True)
    (mod_dir / 'everest.yaml').write_text('- Name: Example\n  Version: 1.0.0\n', encoding='utf-8')
    (maps_dir / 'Map.bin').touch()
    mod_dialog_dir = mod_dir / 'Dialog'
    mod_dialog_dir.mkdir()
    (mod_dialog_dir / 'English.txt').write_text('NAME=English\n', encoding='utf-8')
    (mod_dialog_dir / 'Japanese.txt').write_text('NAME={+BASE}\n', encoding='utf-8')
    (mod_dialog_dir / 'French.txt').write_bytes(b'\xff')
    dialog_dir = tmp_path / 'Content' / 'Dialog'
    dialog_dir.mkdir(parents=True)
    (dialog_dir / 'English.txt').write_bytes(b'\xff')
    (dialog_dir / 'Japanese.txt').write_text('BASE=日本語\n', encoding='utf-8')
    (dialog_dir / 'French.txt').write_bytes(b'\xff')
    saves_dir = tmp_path / 'Saves'
    saves_dir.mkdir()
    if existing_slot is not None:
        (saves_dir / f'{existing_slot}.celeste').write_text(
            normal_save_xml('<SaveData/>'), encoding='utf-8'
        )
    captured: list[CampaignCatalog] = []
    captured_diagnostics: list[tuple[str, ...]] = []
    settings = PistSettings(dialog_lang=lang)

    async def capture_catalog(
        campaign_catalog: CampaignCatalog, *, diagnostics: tuple[str, ...], **kwargs: object
    ) -> None:
        slot = kwargs['save_slot']
        assert getattr(slot, 'number', None) == existing_slot
        assert kwargs['settings'] is settings
        captured.append(campaign_catalog)
        captured_diagnostics.append(diagnostics)

    monkeypatch.setattr(cli, 'browse_maps', capture_catalog)
    monkeypatch.setattr(cli, 'latest_inspection_report', lambda: None)
    asyncio.run(
        cli.browse_game_maps(
            tmp_path,
            None,
            settings=settings,
            settings_store=SettingsStore(tmp_path / 'settings.json'),
            sheet_client=Mock(spec=TencentSmartSheetClient),
            sheet_source=None,
            whitelist_path=None,
            temporary_blacklist_path=None,
            whitelist_full_override=False,
        )
    )
    assert len(captured) == 1
    assert type(captured[0]) is CampaignCatalog
    assert len(captured_diagnostics) == 1
    assert len(captured_diagnostics[0]) == 1
    assert 'English.txt' in captured_diagnostics[0][0]
    assert set(captured[0].dialogs) == {lang, 'en'}
    assert captured[0].dialogs['en']['NAME'] == 'English'
    if lang == 'ja':
        assert captured[0].dialogs['ja']['NAME'] == '日本語'
    assert [camp.ref for camp in captured[0].campaigns] == ['Example']
    loaded_map = next(captured[0].campaigns[0].iter_maps())
    assert isinstance(loaded_map, ModMap)
    assert loaded_map.mod.path == mod_dir
    snapshot = captured[0].mod_for(loaded_map)
    assert snapshot is not None and snapshot.mod is loaded_map.mod
    assert set(snapshot.dialogs) == {lang, 'en'}
    assert set(loaded_map.mod.dialogs) == {'en', 'fr', 'ja'}


def test_pkg_loads() -> None:
    assert __doc__


@pytest.mark.parametrize(
    ('args', 'exit_code', 'usage'),
    [
        (['--help'], 0, 'usage: pist '),
        (['maps', 'browse', '--help'], 0, 'usage: pist maps browse '),
        (['invalid'], 2, 'usage: pist '),
    ],
)
def test_cli_parses_args_without_command_dependencies(
    args: list[str], exit_code: int, usage: str
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            '-E',
            '-c',
            (
                'import sys\n'
                'sys.modules.update(aiohttp=None, pydantic=None, textual=None)\n'
                'from pist.__main__ import main\n'
                'main()\n'
            ),
            *args,
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )

    assert result.returncode == exit_code, result.stderr
    assert (result.stderr if exit_code else result.stdout).startswith(usage)


def test_mod_scan_cli_shows_the_file_list_note(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    path = mods / 'blacklist.txt'
    path.write_bytes(b'\xff')
    monkeypatch.setattr(cli, 'configure_logging', lambda: None)
    monkeypatch.setattr(cli, 'MOD_REPORT_DIR', tmp_path / 'reports')
    monkeypatch.setattr(cli, 'CredentialStore', Mock)
    monkeypatch.setattr(cli, 'SettingsStore', lambda: SettingsStore(tmp_path / 'settings.json'))
    monkeypatch.setattr(sys, 'argv', ['pist', 'mods', 'scan', '--game-dir', str(tmp_path)])
    with pytest.raises(SystemExit) as caught:
        cli.main()
    assert caught.value.code == 1
    assert isinstance(caught.value.__cause__, UnicodeDecodeError)
    error = capsys.readouterr().err
    assert error.count(str(path)) == 1 and '0xff' in error
    assert 'Traceback' not in error


def test_entity_audit_is_a_pist_subcommand() -> None:
    args = build_parser().parse_args(
        ['entities', 'audit', 'report.json', '--game-dir', 'C:/Celeste']
    )

    assert args.command == 'entities'
    assert args.entities_command == 'audit'
    assert args.input_path.name == 'report.json'
    assert args.game_dir.name == 'Celeste'


def test_map_browse_distinguishes_implicit_and_explicit_slot() -> None:
    parser = build_parser()
    args = parser.parse_args(['maps', 'browse'])

    assert args.save_slot is None
    assert parser.parse_args(['maps', 'browse', '--save-slot', '0']).save_slot == 0
    with pytest.raises(SystemExit):
        parser.parse_args(['mods', 'browse'])


def test_saved_record_sync_uses_association_instead_of_a_write_mode() -> None:
    parser = build_parser()

    args = parser.parse_args(['records', 'sync', '42'])

    assert args.record_id == 42
    for flag in ('--add', '--update'):
        with pytest.raises(SystemExit):
            parser.parse_args(['records', 'sync', '42', flag])


def test_records_browse_requires_no_game_or_save_configuration() -> None:
    args = build_parser().parse_args(['records', 'browse'])
    assert args.command == 'records'
    assert args.records_command == 'browse'
    assert not hasattr(args, 'game_dir')


def test_extract_smart_sheet_file_id_from_url() -> None:
    assert (
        extract_file_id('https://docs.qq.com/smartsheet/DV05RU0tncXp6T1dG?tab=table')
        == 'DV05RU0tncXp6T1dG'
    )


def test_response_envelope_validates_json_data() -> None:
    resp = TencentApiResp.model_validate({'ret': 0, 'data': {'name': 'value'}})
    assert resp.data == {'name': 'value'}


def test_operation_result_must_match_its_model() -> None:
    with pytest.raises(ValidationError):
        FieldsResult.model_validate(['not', 'an object'])


def test_credentials_are_serialized_and_validated_by_pydantic() -> None:
    credentials = TencentDocsCredentials(client_id='id', access_token='token', open_id='open-id')
    assert TencentDocsCredentials.model_validate_json(credentials.model_dump_json()) == credentials
    with pytest.raises(ValidationError):
        TencentDocsCredentials.model_validate_json('{"client_id":"id"}')
