"""Installation detection, version checks and independent offline Mod scans."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
lazy from pathlib import Path

import pytest
from dncil.cil.body.reader import read_method_body_from_bytes

from berries import GameInstallation
from berries.cli import main
from berries.game.assemblies import AssemblyInfo
from berries.game.campaigns import CampaignCatalog
from berries.game.mods import ModManager, ModScanner
from berries.game.mods.dependencies import BuiltinVersions
from berries.game.version import DUMMY_VERSION, Version


def _assembly(*, modded: bool, version: str | None = None) -> MagicMock:
    """Stub the PE tables, but decode real tiny CIL method bodies."""
    pe = MagicMock()
    pe.__enter__.return_value = pe
    tables = pe.net.mdtables
    types = [
        SimpleNamespace(
            TypeNamespace='Celeste', TypeName='Celeste', struct=SimpleNamespace(MethodList_Index=1)
        )
    ]
    methods = [SimpleNamespace(Name='orig_ctor_Celeste' if modded else '.ctor', Rva=1)]
    # ldarg.0, ldc.i4.1, ldc.i4.4, ldc.i4.0, ldc.i4.0, newobj, stfld Version, ret
    bodies = {1: bytes.fromhex('42 02 17 1a 16 16 73 0100000a 7d 01000004 2a')}
    tables.Field.number = 4
    tables.Field.get_with_row_index.return_value.Name = 'Version'
    if modded:
        types.append(
            SimpleNamespace(
                TypeNamespace='Celeste.Mod',
                TypeName='Everest',
                struct=SimpleNamespace(MethodList_Index=2),
            )
        )
        methods.append(SimpleNamespace(Name='.cctor', Rva=2))
        # ldstr, stsfld VersionString, ret. MonoMod emits a MemberRef here.
        bodies[2] = bytes.fromhex('2e 72 01000070 80 0200000a 2a') if version else b'\x06\x2a'
        tables.MemberRef.number = 10
        tables.MemberRef.get_with_row_index.return_value.Name = 'VersionString'
        pe.net.user_strings.get.return_value = version
    tables.TypeDef = types
    tables.MethodDef.__len__.return_value = len(methods)
    tables.MethodDef.get_with_row_index.side_effect = lambda rid: methods[rid - 1]
    pe.get_data.side_effect = bodies.__getitem__
    return pe


def test_modded_app_host_and_game_versions_are_read_once(tmp_path: Path) -> None:
    (tmp_path / 'Celeste.exe').touch()
    (tmp_path / 'Celeste.dll').touch()
    native = MagicMock()
    native.__enter__.return_value.net = None
    native.__enter__.return_value.OPTIONAL_HEADER.DATA_DIRECTORY = []
    dll = _assembly(modded=True, version='1.6771.0-ultra-54eab-stable')
    with patch('dnfile.dnPE', side_effect=[native, dll]) as parse:
        game = GameInstallation(tmp_path)
        assert not parse.called
        loader = game.mod_loader
        assert loader is not None
        assert game.assembly_info is not None and game.assembly_info.has_mod_loader
        assert loader.version.text == '1.6771.0-ultra-54eab-stable'
        assert loader.data_dir == game.game_dir == tmp_path
        assert loader.mods_dir == tmp_path / 'Mods'
        assert game.version == Version('1.4.0.0')
        assert BuiltinVersions.from_assembly(game.assembly_info) == BuiltinVersions(
            game=game.version, mod_loader=loader.version
        )
        assert parse.call_count == 2
        dll.net.user_strings.get.assert_called_once_with(1)
        dll.net.strings.get.assert_not_called()
        assert not loader.mods_dir.exists()


@pytest.mark.parametrize(
    ('constants', 'expected'),
    [
        ('17 1a', '1.4'),
        ('17 1a 1f 0c', '1.4.12'),
        ('17 1a 16 16', '1.4.0.0'),
        ('1e 17 1a 16 16', '1.4.0.0'),
    ],
)
def test_game_version_uses_only_constructor_arguments(
    tmp_path: Path, constants: str, expected: str
) -> None:
    (tmp_path / 'Celeste.exe').touch()
    pe = _assembly(modded=False)
    # An earlier integer is separated from the arguments by pop and ldarg.0.
    code = bytes.fromhex(f'1e 26 02 {constants} 73 0100000a 7d 01000004 2a')
    body = read_method_body_from_bytes(bytes([(len(code) << 2) | 2]) + code)
    with (
        patch('dnfile.dnPE', return_value=pe),
        patch(
            'berries.game.assemblies.read_method_body_from_bytes',
            return_value=SimpleNamespace(instructions=iter(body.instructions)),
        ),
    ):
        assert GameInstallation(tmp_path).version == Version(expected)


def test_vanilla_exe_takes_precedence_over_leftover_mod_files(tmp_path: Path) -> None:
    for filename in ('Celeste.exe', 'Celeste.dll', 'Celeste.Mod.mm.dll'):
        (tmp_path / filename).touch()
    (tmp_path / 'Mods' / 'Leftover').mkdir(parents=True)
    with patch('dnfile.dnPE', side_effect=[_assembly(modded=False)]):
        game = GameInstallation(tmp_path)
        assert game.version == Version('1.4.0.0')
        assert game.mod_loader is None
        assert not CampaignCatalog.from_installation(game).loaded_mods
        report = ModScanner(tmp_path).scan()
        assert len(report.mods) == 1
        assert not CampaignCatalog.from_installation(game, scan_report=report).loaded_mods


def test_catalog_reuses_offline_detection_but_reads_fresh_content(tmp_path: Path) -> None:
    (tmp_path / 'Mods' / 'Pack').mkdir(parents=True)
    assert AssemblyInfo.from_game_dir(tmp_path) is None
    assert BuiltinVersions.from_game_dir(tmp_path) == BuiltinVersions()
    game = GameInstallation(tmp_path)
    assert game.assembly_info is None
    assert game.mod_loader is None and game.version is None
    first = CampaignCatalog.from_installation(game)
    assert len(first.loaded_mods) == 1
    assert first.loaded_mods == CampaignCatalog.from_game_dir(tmp_path).loaded_mods

    (tmp_path / 'Mods' / 'Second').mkdir()
    (tmp_path / 'Celeste.exe').touch()
    with patch('dnfile.dnPE', return_value=_assembly(modded=False)) as parse:
        assert len(CampaignCatalog.from_installation(game).loaded_mods) == 2
        parse.assert_not_called()
        assert not CampaignCatalog.from_game_dir(tmp_path).loaded_mods
        parse.assert_called_once()


def test_loader_with_unknown_version_can_scan_mods(tmp_path: Path) -> None:
    (tmp_path / 'Mods' / 'Pack').mkdir(parents=True)
    (tmp_path / 'Celeste.dll').touch()
    with patch('dnfile.dnPE', return_value=_assembly(modded=True)):
        game = GameInstallation(tmp_path)
        assert game.assembly_info is not None and game.assembly_info.has_mod_loader
        loader = game.mod_loader
        assert loader is not None and loader.version.text == DUMMY_VERSION.text
        assert len(loader.scan_mods().mods) == 1


def test_vanilla_game_without_a_version_is_still_detected(tmp_path: Path) -> None:
    (tmp_path / 'Celeste.exe').touch()
    (tmp_path / 'Mods' / 'Leftover').mkdir(parents=True)
    vanilla = _assembly(modded=False)
    vanilla.get_data.side_effect = None
    vanilla.get_data.return_value = b'\x06\x2a'  # Empty constructor.
    with patch('dnfile.dnPE', return_value=vanilla) as parse:
        game = GameInstallation(tmp_path)
        info = game.assembly_info
        assert info is not None
        assert info.game_version.text == DUMMY_VERSION.text
        assert info.mod_loader_version is None
        assert not info.has_mod_loader
        assert BuiltinVersions.from_assembly(info) == BuiltinVersions()
        catalog = CampaignCatalog.from_installation(game)
        assert not catalog.loaded_mods
        parse.assert_called_once()


@pytest.mark.parametrize('version', [None, '0.0.0-dev'])
def test_only_unknown_loader_versions_are_assumed(tmp_path: Path, version: str | None) -> None:
    (tmp_path / 'Celeste.dll').touch()
    mod_path = tmp_path / 'Mods' / 'Test'
    mod_path.mkdir(parents=True)
    (mod_path / 'everest.yaml').write_text(
        '- Name: Test\n  Dependencies: [{Name: EverestCore, Version: 1.6800}]\n',
        encoding='utf-8',
    )
    with patch('dnfile.dnPE', return_value=_assembly(modded=True, version=version)):
        manager = ModManager.from_game_dir(tmp_path)
    assert manager.builtin_versions.game == Version('1.4.0.0')
    view = manager.inspect()
    (status,) = view.dependencies(view.providers('Test')[0])
    if version is None:
        assert manager.builtin_versions.mod_loader is None
        assert status.state == 'assumed' and status.current_version is None
    else:
        loader = manager.builtin_versions.mod_loader
        assert loader is not None and loader.text == version
        assert status.state == 'satisfied'
        assert status.current_version is not None and status.current_version.text == version


def test_assembly_detections_keep_distinct_version_sources() -> None:
    game = Version(1, 4)
    unknown = AssemblyInfo(game, DUMMY_VERSION)
    development = AssemblyInfo(game, Version('0.0.0-dev'))
    assert unknown != development
    assert unknown != AssemblyInfo(game, DUMMY_VERSION)


def test_builtin_versions_only_omit_the_exact_placeholder() -> None:
    game = Version(0, 0, 0)
    loader = Version('0.0.0-dev')
    assert game == loader == DUMMY_VERSION
    versions = BuiltinVersions.from_assembly(AssemblyInfo(game, loader))
    assert versions.game is game
    assert versions.mod_loader is loader
    placeholder = Version('0.0.0-dummy')
    assert (
        BuiltinVersions.from_assembly(AssemblyInfo(placeholder, placeholder)) == BuiltinVersions()
    )


def test_builtin_versions_from_directory_and_partial_overrides(tmp_path: Path) -> None:
    (tmp_path / 'Celeste.dll').touch()
    with patch('dnfile.dnPE', return_value=_assembly(modded=True, version='1.6771.0')) as parse:
        detected = BuiltinVersions.from_game_dir(tmp_path)
        parse.assert_called_once()
    game = Version('1.4.0.0')
    loader = Version('1.6771.0')
    newer = Version('1.6800.0')
    assert detected.override(BuiltinVersions(mod_loader=newer)) == BuiltinVersions(
        game=game, mod_loader=newer
    )
    older = Version('1.3')
    assert detected.override(BuiltinVersions(game=older)) == BuiltinVersions(
        game=older, mod_loader=loader
    )
    assert detected == BuiltinVersions(game=game, mod_loader=loader)


def test_broken_assembly_is_not_classified_as_vanilla(tmp_path: Path) -> None:
    (tmp_path / 'Celeste.dll').write_bytes(b'bad assembly')
    with pytest.raises(ValueError, match=r'Celeste\.dll') as exc:
        _ = GameInstallation(tmp_path).mod_loader
    assert exc.value.__cause__ is not None


def test_unreadable_clr_and_incomplete_app_host_are_not_offline(tmp_path: Path) -> None:
    (tmp_path / 'Celeste.exe').touch()
    with patch('dnfile.dnPE') as parse:
        pe = parse.return_value.__enter__.return_value
        pe.net = None
        header = SimpleNamespace(VirtualAddress=1)
        pe.OPTIONAL_HEADER.DATA_DIRECTORY = [None] * 14 + [header]
        with pytest.raises(ValueError, match='Invalid CLR header'):
            _ = GameInstallation(tmp_path).mod_loader
        header.VirtualAddress = 0
        with pytest.raises(FileNotFoundError, match=r'Celeste\.dll'):
            _ = GameInstallation(tmp_path).mod_loader


@pytest.mark.usefixtures('isolated_cli')
def test_detected_versions_feed_catalog_and_manager_with_cli_overrides(tmp_path: Path) -> None:
    (tmp_path / 'Celeste.dll').touch()
    mod_path = tmp_path / 'Mods' / 'Test'
    mod_path.mkdir(parents=True)
    (mod_path / 'everest.yaml').write_text(
        '- Name: Test\n  Dependencies:\n  - {Name: EverestCore, Version: 1.6800}\n'
        '  - {Name: Celeste, Version: 1.5}\n',
        encoding='utf-8',
    )
    with patch('dnfile.dnPE', return_value=_assembly(modded=True, version='1.6771.0')):
        assert ModManager.from_game_dir(tmp_path).check().issues
        assert CampaignCatalog.from_game_dir(tmp_path).unloaded_mods
        check = ['mods', 'check', '-g', str(tmp_path)]
        assert main(check) == 1
        assert main([*check, '--everest-version', '1.6800']) == 1
        assert main([*check, '--everest-version', '1.6800', '--celeste-version', '1.5']) == 0


@pytest.mark.usefixtures('isolated_cli')
def test_xdg_scan_catalog_and_switch_use_the_same_directory(tmp_path: Path) -> None:
    game_dir = tmp_path / 'Game'
    data_dir = tmp_path / 'Data' / 'Everest'
    (game_dir / 'Mods' / 'Local').mkdir(parents=True)
    (data_dir / 'Mods' / 'Other').mkdir(parents=True)
    old_report = ModScanner(game_dir).scan()
    (game_dir / 'EverestXDGFlag').touch()
    (game_dir / 'Celeste.dll').touch()
    with (
        patch('berries.game.mods.paths.user_data_path', return_value=data_dir),
        patch('dnfile.dnPE', return_value=_assembly(modded=True)),
    ):
        game = GameInstallation(game_dir)
        loader = game.mod_loader
        assert loader is not None and loader.data_dir == data_dir
        assert loader.mods_dir == data_dir / 'Mods'
        report = loader.scan_mods()
        assert [mod.filename for mod in report.mods] == ['Other']
        assert len(CampaignCatalog.from_installation(game, scan_report=report).loaded_mods) == 1
        with pytest.raises(ValueError, match='different game directory'):
            CampaignCatalog.from_installation(game, scan_report=old_report)
        assert main(['mods', 'disable', '-g', str(game_dir), 'Other', '--apply']) == 0
        assert (loader.mods_dir / 'blacklist.txt').read_text(encoding='utf-8').splitlines() == [
            'Other'
        ]
        assert not (game_dir / 'Mods' / 'blacklist.txt').exists()
        assert not loader.scan_mods().enabled_mods
