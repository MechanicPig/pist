"""The same replay controls dependency checks, content order and diagnostic commands."""

import json
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile
lazy from collections.abc import Sequence

import pytest

from berries.cli import main
from berries.game.campaigns import CampaignCatalog
from berries.game.dialog_sources import trace_dialog
from berries.game.installation import GameInstallation
from berries.game.mods import ModManager, ModScanner
from berries.game.mods.dependencies import (
    BuiltinVersions,
    load_everest,
    loading_strategy_context,
    resolve_mod_loading,
)
from berries.game.version import Version
from test_support.mod_factory import make_metadata, make_mod_info
lazy from berries.game.mods.dependencies import ModLoading
lazy from berries.game.mods.inventory import ModInfo


def _reverse[M: ModInfo](mods: Sequence[M], *, builtin_versions: BuiltinVersions) -> ModLoading[M]:
    return load_everest(reversed(mods), builtin_versions=builtin_versions)


def _reverse_content[M: ModInfo](
    mods: Sequence[M], *, builtin_versions: BuiltinVersions
) -> ModLoading[M]:
    loaded = load_everest(mods, builtin_versions=builtin_versions)
    return replace(loaded, mods=tuple(reversed(loaded.mods)))


def test_context_scopes_replays_and_explicit_strategy_wins() -> None:
    first, last = [make_mod_info(name, make_metadata('Same')) for name in ('A', 'B')]
    manager = ModManager([first, last])
    with loading_strategy_context(_reverse):
        view = manager.inspect()
        assert view.check.loading.providers['Same'].mod is last
        assert view.modules[1].loaded and not view.modules[0].loaded
        assert view.issues[0].source.mod is first
        with loading_strategy_context(load_everest):
            assert manager.check().loading.mods == (first,)
        assert manager.check().loading.mods == (last,)
        assert resolve_mod_loading([first, last], strategy=load_everest).mods == (first,)
    assert manager.check().loading.mods == (first,)
    assert view.check.loading.mods == (last,)


def test_strategy_survives_previews_and_does_not_reorder_selections() -> None:
    a, b, c = [make_mod_info(name, make_metadata(name)) for name in 'ABC']
    manager = ModManager([a, b], loading_strategy=_reverse)
    assert manager.selection.enabled == ('A', 'B')
    assert manager.with_selection(manager.selection).check().loading.mods == (b, a)
    assert manager.resolve(['A', 'B']).loading.mods == (b, a)
    assert manager.add(c).loading.mods == (c, b, a)
    expanded = manager.with_added(c)
    assert expanded.enable('C').loading.mods == (c, b, a)
    assert expanded.enable('C', recursive=True).loading.mods == (c, b, a)
    assert expanded.remove('C').loading.mods == (b, a)
    assert expanded.disable('C').loading.mods == (b, a)


def test_solver_replays_each_choice_with_the_same_strategy_and_versions() -> None:
    helper = make_mod_info('Core', make_metadata('EverestCore'))
    low = make_mod_info('Low', make_metadata('Consumer'))
    versions = BuiltinVersions(mod_loader=Version('1.6'))
    calls: list[list[str]] = []

    def replay[M: ModInfo](
        mods: Sequence[M], *, builtin_versions: BuiltinVersions
    ) -> ModLoading[M]:
        assert builtin_versions == versions
        calls.append([mod.filename for mod in mods])
        return load_everest(mods, builtin_versions=builtin_versions)

    high = make_mod_info(
        'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
    )
    manager = ModManager(
        [helper, high, low],
        disabled=['High', 'Low'],
        builtin_versions=versions,
        loading_strategy=replay,
    )
    result = manager.resolve('Consumer', incremental=True)
    assert result.can_apply() and result.loading.mods == (helper, low)
    assert calls == [['Core', 'High'], ['Core', 'Low']]


def test_incremental_replay_includes_baseline_and_restores_strategy_on_failure() -> None:
    broken = make_mod_info('Broken', make_metadata('Map', 'Missing'))
    # Only alternative choices can require a baseline comparison during backtracking.
    low = make_mod_info('Low', make_metadata('Helper'))
    high = make_mod_info('High', make_metadata('Helper', version='1.2'))
    manager = ModManager([broken, low, high], disabled=['Low', 'High'])

    def fail_on_baseline[M: ModInfo](
        mods: Sequence[M], *, builtin_versions: BuiltinVersions
    ) -> ModLoading[M]:
        if len(mods) == 1 and mods[0] is broken:
            raise RuntimeError('baseline')
        return load_everest(mods, builtin_versions=builtin_versions)

    with pytest.raises(RuntimeError, match='baseline'), loading_strategy_context(fail_on_baseline):
        manager.resolve('Helper', incremental=True)
    assert manager.check().loading.issues[0].provider.mod is broken


@pytest.fixture
def game(tmp_path: Path) -> Path:
    mods = tmp_path / 'Mods'
    mods.mkdir()
    for name in ('A', 'B'):
        with ZipFile(mods / f'{name}.zip', 'w') as archive:
            archive.writestr('everest.yaml', f'- Name: {name}\n  Version: 1.0\n')
            archive.writestr('Maps/Pack/Map.bin', b'')
            archive.writestr('Dialog/English.txt', f'Pack_Map={name}\n')
    return tmp_path


def test_strategy_drives_both_catalog_entries_and_single_key_queries(game: Path) -> None:
    inventory = ModScanner(game).scan_manifests()
    for manager in (
        ModManager.from_inventory(inventory, loading_strategy=_reverse),
        ModManager.from_game_dir(game, loading_strategy=_reverse),
    ):
        assert [m.filename for m in manager.check().loading.mods] == ['B.zip', 'A.zip']
    report = ModScanner(game).scan()
    for catalog in (
        CampaignCatalog.from_game_dir(game, loading_strategy=_reverse),
        CampaignCatalog.from_installation(
            GameInstallation(game), scan_report=report, loading_strategy=_reverse
        ),
    ):
        assert catalog.dialogs['en']['PACK_MAP'] == 'A'
        assert list(catalog.loaded_mods) == [m.mod for m in reversed(report.mods)]
        (override,) = catalog.overrides
        assert catalog.mod_for(override.replacement) == report.mods[0]
    trace = trace_dialog(game, 'PACK_MAP', loading_strategy=_reverse)
    assert trace.value == 'A'
    assert [(d.order, d.raw) for d in trace.definitions] == [(1, 'B'), (2, 'A')]
    assert trace_dialog(game, 'PACK_MAP').value == 'B'


@pytest.mark.usefixtures('isolated_cli')
def test_cli_uses_the_same_order_across_queries(
    game: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    options = ['-g', str(game), '--json']
    with loading_strategy_context(_reverse_content):
        assert main(['mods', 'load-order', *options]) == 0
        assert json.loads(capsys.readouterr().out) == [
            {'file': 'B.zip', 'order': 1},
            {'file': 'A.zip', 'order': 2},
        ]
        assert main(['mods', 'load-order', '--modules', *options]) == 0
        assert [row['name'] for row in json.loads(capsys.readouterr().out)] == ['A', 'B']
        assert main(['maps', 'overrides', *options]) == 0
        (row,) = json.loads(capsys.readouterr().out)
        assert row['map'] == 'Maps/Pack/Map.bin'
        assert Path(row['previous']).name == 'B.zip'
        assert Path(row['replacement']).name == 'A.zip'
        assert main(['maps', 'list', *options]) == 0
        (row,) = json.loads(capsys.readouterr().out)
        assert row['name'] == 'A' and Path(row['source']).name == 'A.zip'
        assert main(['dialog', 'definitions', 'PACK_MAP', *options]) == 0
        assert json.loads(capsys.readouterr().out)['value'] == 'A'
