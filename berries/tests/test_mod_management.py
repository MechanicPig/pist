"""Dependency planning against mods, followed by Everest loading."""

from pathlib import Path, PurePosixPath

import pytest

from berries.game.mods import LocalMod, ModManager, ModScanner
from berries.game.mods.dependencies import (
    BuiltinVersions,
    DepDecl,
    Dependency,
    DepGraph,
    DepIssue,
    DuplicateName,
    IncompatibleDep,
    ModConflictRule,
    iter_deps,
    resolve_mod_loading,
)
from berries.game.mods.inventory import ModInfo, Provider
from berries.game.mods.management import (
    ModCheck,
    ModDisablePlan,
    ModEnablePlan,
    ModPlan,
    ModRemoval,
    ModResolvePlan,
)
from berries.game.mods.manifest import ModuleMeta, ModuleSpec
from berries.game.mods.resolution import ResolutionConflict
from berries.game.mods.scanner import ModScanError, ModSnapshot
from berries.game.mods.selection import ModChanges, ModSelection
from berries.game.version import Version
from test_support.mod_factory import make_mod_snapshot


def _dep(value: str) -> ModuleSpec:
    name, _, version = value.partition('@')
    return ModuleSpec(name=name, version=Version(version) if version else None)


def _mod(
    name: str,
    *required: str,
    optional: tuple[str, ...] = (),
    file: str | None = None,
    version: str = '1.0',
) -> ModSnapshot:
    return make_mod_snapshot(
        path=file or f'{name}.zip',
        metadata_name=name,
        metadata_version=version,
        dependencies=[_dep(item) for item in required],
        optional_dependencies=[_dep(item) for item in optional],
    )


def test_mod_reads_and_add_do_not_probe_an_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from berries.game.mods import scanner as scanner_module

    monkeypatch.delattr(scanner_module, 'mods_dir')
    source = tmp_path / 'Download'
    source.mkdir()
    scanner = ModScanner()
    info = scanner.read_mod_info(source)
    snapshot = scanner.read_mod_snapshot(source)
    assert info is not None and snapshot is not None and info.manifest == snapshot.manifest
    assert ModManager([]).add(source).added == ('Download',)
    for scan in (scanner.scan, scanner.scan_manifests):
        with pytest.raises(ValueError, match='game directory'):
            scan()


def test_add_reuses_info_and_snapshot_without_opening_their_sources(tmp_path: Path) -> None:
    source = tmp_path / 'New'
    source.mkdir()
    manifest = source / 'everest.yaml'
    manifest.write_text('- Name: New\n  Dependencies: [{Name: Helper}]\n', encoding='utf-8')
    info = ModScanner(tmp_path).read_mod_info(source)
    assert info is not None
    manifest.write_text('- Name: Changed\n', encoding='utf-8')
    helper = _mod('Helper')
    manager = ModManager([])
    plan = manager.add([info, helper])
    assert plan.can_apply()
    assert plan.added == ('Helper.zip', 'New')
    assert plan.loading.providers['New'].mod is info
    assert plan.loading.providers['Helper'].mod is helper
    assert manager.add(info).resolution_issues
    assert 'Changed' in manager.add(source).loading.providers
    assert not manager.mods


def test_with_added_separates_inventory_from_activation(monkeypatch: pytest.MonkeyPatch) -> None:
    from berries.game.mods.management import manager as manager_module

    manager = ModManager(
        [_mod('Existing')], skipped_filenames='Bad.zip', occupied_filenames='Notes.txt'
    )
    new = _mod('Candidate')
    with monkeypatch.context() as patch:
        patch.delattr(manager_module, 'resolve_mod_loading')
        patch.delattr(manager_module, 'select_mods')
        expanded = manager.with_added(new)
    assert expanded.selection.enabled == ('Existing.zip',)
    assert expanded.selection.disabled == ('Candidate.zip',)
    assert expanded.mods[new.filename] is new
    assert expanded.skipped_filenames == ('Bad.zip',)
    assert new.filename not in manager.mods
    for name in ('Bad.zip', 'Notes.txt', new.filename):
        with pytest.raises(ValueError, match='Unavailable'):
            expanded.with_added(_mod('Extra', file=name))
    assert expanded.resolve('Candidate').selection.enabled == ('Candidate.zip',)


def test_add_and_recursive_enable_share_resolution_options() -> None:
    manager = ModManager(
        [_mod('Base'), _mod('H', file='High', version='1.5'), _mod('H', file='Low'), _mod('Opt')],
        disabled=['High', 'Low', 'Opt.zip'],
    )
    new = _mod('Map', 'H', optional=('Opt',))
    expanded = manager.with_added(new)
    rule = ModConflictRule('Base', 'Map')
    for plan in (
        manager.add(new, keep_disabled='High', include_optional=True),
        expanded.enable('Map.zip', recursive=True, keep_disabled='High', include_optional=True),
        expanded.resolve(
            keep_enabled='Map.zip', incremental=True, keep_disabled='High', include_optional=True
        ),
    ):
        assert plan.can_apply()
        assert plan.selection.enabled_set == {'Base.zip', 'Map.zip', 'Low', 'Opt.zip'}
    for conflict in (
        manager.add(new, conflicts=[rule]),
        expanded.enable('Map.zip', recursive=True, conflicts=[rule]),
    ):
        assert not conflict.can_apply(allow_issues=True)
        assert any(
            isinstance(i, ResolutionConflict) and rule in i.rules
            for i in conflict.resolution_issues
        )
    with pytest.raises(ValueError, match='recursive'):
        expanded.enable('Map.zip', conflicts=iter([rule]))
    with pytest.raises(ValueError, match='recursive'):
        expanded.enable('Map.zip', keep_disabled='High')


def test_add_preserves_custom_registration_order_even_when_nothing_is_added(tmp_path: Path) -> None:
    manager = ModManager([_mod('Lib', file='Z.zip'), _mod('Lib', file='A.zip')])
    before = manager.check()
    assert before.loading.providers['Lib'].filename == 'Z.zip'
    bad = tmp_path / 'Bad.zip'
    bad.write_bytes(b'not a ZIP')
    errors: list[ModScanError] = []
    for plan in (manager.add([]), manager.add(bad, on_error=errors.append)):
        assert not plan.added
        assert plan.graph is manager.graph
        assert plan.selection == before.selection
        assert plan.loading == before.loading
    assert [error.mod_path for error in errors] == [bad]

    new = _mod('Independent')
    expanded = manager.with_added(new)
    assert tuple(expanded.mods) == ('Z.zip', 'A.zip', 'Independent.zip')
    plan = manager.add(new)
    assert plan.selection.enabled == tuple(expanded.mods)
    assert plan.loading.providers['Lib'] == before.loading.providers['Lib']


def test_add_inserts_new_mods_in_scanner_order() -> None:
    manager = ModManager([_mod('Lib', file='Z.zip'), _mod('Dir', file='Dir')])
    expanded = manager.with_added([_mod('Another', file='Another'), _mod('Lib', file='A.zip')])
    assert tuple(expanded.mods) == ('A.zip', 'Z.zip', 'Another', 'Dir')
    assert expanded.selection.enabled == manager.selection.enabled
    assert expanded.enable('A.zip').loading.providers['Lib'].filename == 'A.zip'


def test_add_mixes_paths_and_info_in_one_pass(tmp_path: Path) -> None:
    source = tmp_path / 'Map'
    source.mkdir()
    (source / 'everest.yaml').write_text(
        '- Name: Map\n  Dependencies: [{Name: Lib}]\n', encoding='utf-8'
    )
    lib = _mod('Lib')
    manager = ModManager([])
    plan = manager.add(mods=iter([source, lib]))
    assert plan.can_apply() and plan.added == ('Lib.zip', 'Map')
    assert plan.loading.providers['Lib'].mod is lib
    with pytest.raises(ValueError, match='Unavailable Mod filename'):
        manager.add([lib, tmp_path / lib.filename])
    with pytest.raises(ValueError, match='Unavailable Mod filename'):
        manager.add([source, _mod('Other', file='Map')])


def test_add_skipped_path_does_not_hide_a_supplied_mod(tmp_path: Path) -> None:
    bad = tmp_path / 'Helper.zip'
    bad.write_bytes(b'not a ZIP')
    helper = _mod('Helper')
    errors: list[ModScanError] = []
    plan = ModManager([]).add([bad, helper], on_error=errors.append)
    assert [error.mod_path for error in errors] == [bad]
    assert plan.added == ('Helper.zip',)
    assert plan.loading.providers['Helper'].mod is helper


@pytest.mark.parametrize('name', ['Cache', 'blacklist.txt', 'Ignored', 'Skipped.zip', 'Map.zip'])
def test_add_info_respects_occupied_and_reserved_names(name: str) -> None:
    manager = ModManager(
        [_mod('Map')], occupied_filenames=['Ignored'], skipped_filenames=['Skipped.zip']
    )
    with pytest.raises(ValueError, match='Unavailable Mod filename'):
        manager.add(_mod('Other', file=name))


@pytest.mark.parametrize('relative', ['.', '..'])
def test_add_info_keeps_the_mod_filename_at_read_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: str
) -> None:
    mod_path = tmp_path / 'Downloaded'
    child = mod_path / 'child'
    child.mkdir(parents=True)
    monkeypatch.chdir(mod_path if relative == '.' else child)
    info = ModScanner(tmp_path).read_mod_info(Path(relative))
    assert info is not None
    monkeypatch.chdir(tmp_path)
    plan = ModManager([]).add(info)
    assert plan.added == ('Downloaded',)
    assert plan.loading.providers['_dir_Downloaded'].mod is info


def test_loader_restarts_delayed_queue_and_waits_for_transitive_optional() -> None:
    first = _mod('A', 'B')
    second = _mod('B', 'D')
    third = _mod('C', 'D')
    last = _mod('D')
    result = resolve_mod_loading([first, second, third, last])
    assert result.mods == (last, second, first, third)

    first = _mod('A', optional=('B',))
    second = _mod('B', 'C')
    third = _mod('C', optional=('Missing',))
    result = resolve_mod_loading([first, second, third])
    assert result.mods == (third, second, first)
    assert not result.issues


def test_loader_optional_cycle_and_incompatible_delayed_optional() -> None:
    first = _mod('A', optional=('B',))
    second = _mod('B', optional=('A',))
    assert resolve_mod_loading([first, second]).mods == (first, second)
    bad = _mod('B', optional=('Absent',), version='2.0')
    result = resolve_mod_loading([first, bad])
    assert result.mods == (bad,)
    assert result.issues[0].optional[0].loaded is bad.primary


def test_diagnose_distinguishes_status_and_preserves_provider_and_requirements() -> None:
    root = _mod('Root', 'Helper', 'Old@1.1', 'missing', 'B', 'Broken')
    cycle = _mod('B', 'C')
    manager = ModManager(
        [
            root,
            _mod('Helper'),
            _mod('Old'),
            _mod('Missing'),
            cycle,
            _mod('C', 'B'),
            _mod('Broken', 'Absent'),
            _mod('Optional', optional=('Old@2.0',)),
        ],
        disabled=['Helper.zip'],
    )
    issues = manager.check().issues
    assert [(i.name, i.kind, i.spec.name if isinstance(i, DepIssue) else None) for i in issues] == [
        ('Root', 'disabled', 'Helper'),
        ('Root', 'version', 'Old'),
        ('Root', 'missing', 'missing'),
        ('Root', 'blocked', 'B'),
        ('Root', 'blocked', 'Broken'),
        ('B', 'cycle', 'C'),
        ('C', 'cycle', 'B'),
        ('Broken', 'missing', 'Absent'),
        ('Optional', 'version', 'Old'),
    ]
    assert issues[0].providers[0].filename == 'Helper.zip'
    assert isinstance(issues[-1], IncompatibleDep)
    assert issues[-1].optional
    assert issues[-1].spec == _dep('Old@2.0')
    assert [i.kind for i in manager.resolve(['B']).issues] == ['cycle', 'cycle']


def test_recursive_selection_resolves_versions_and_pins_multi_entry_mods() -> None:
    bundle = ModSnapshot(
        mod=LocalMod('Pack.zip'),
        is_archive=True,
        manifest=(
            ModuleMeta(name='Main', dependencies=(_dep('Engine@2.0'),)),
            ModuleMeta(name='Inner', dependencies=(_dep('Leaf'), _dep('Main'))),
        ),
    )
    mods = [
        _mod('Root', 'Inner', 'API', 'Celeste', 'EverestCore', optional=('Opt',)),
        bundle,
        _mod('Engine', file='Old.zip'),
        _mod('Engine', 'NotInstalled', version='2.4', file='Newest.zip'),
        _mod('Engine', version='2.1', file='Good.zip'),
        _mod('Leaf'),
        _mod('Opt'),
    ]
    manager = ModManager(mods, disabled=[m.filename for m in mods])
    plan = manager.resolve(['Root'])
    assert not plan.issues
    assert (
        plan.selection.enabled
        == plan.changes.to_enable
        == ('Root.zip', 'Pack.zip', 'Good.zip', 'Leaf.zip')
    )
    assert plan.selection.disabled == ('Old.zip', 'Newest.zip', 'Opt.zip')
    assert type(plan) is ModResolvePlan
    enabled = manager.enable(['Root.zip'], recursive=True)
    assert enabled.selection == plan.selection
    assert enabled.loading == plan.loading
    assert enabled.issues == plan.issues
    assert enabled.changes == plan.changes
    assert manager.resolve(['Inner']).selection.enabled == ('Pack.zip', 'Good.zip', 'Leaf.zip')
    assert manager.enable(['Pack.zip']).changes.to_enable == ('Pack.zip',)
    assert manager.check().selection.enabled == ()


def test_resolution_combines_constraints_and_does_not_use_pep440() -> None:
    manager = ModManager(
        [
            _mod('A', 'Lib@1.0.0'),
            _mod('B', 'Lib@1.0.1.2'),
            _mod('Lib', version='2.2', file='Major.zip'),
            _mod('Lib', version='1.0.1', file='Short.zip'),
            _mod('Lib', version='1.0.1.2-beta', file='Good.zip'),
            _mod('Lib', version='0.0.5', file='Dev.zip'),
        ]
    )
    assert manager.resolve(['A', 'B']).selection.enabled == ('A.zip', 'B.zip', 'Good.zip')
    assert not manager.resolve(['A', 'B'], keep_enabled='Dev.zip').issues
    assert manager.resolve('B', keep_enabled='Short.zip').issues[0].kind == 'version'
    assert manager.check().issues[0].kind == 'duplicate'
    with pytest.raises(ValueError, match='Unknown Mod filename'):
        manager.disable(['Lib'])
    with pytest.raises(ValueError, match='Unknown'):
        manager.resolve(['lib'])


def test_optional_constraints_apply_only_if_selected() -> None:
    manager = ModManager(
        [
            _mod('Root', optional=('Lib@1.0',)),
            _mod('Other', 'Lib@1.0'),
            _mod('Lib', file='Two.zip', version='2.0'),
            _mod('Lib', file='One.zip'),
        ]
    )
    assert manager.resolve(['Root']).selection.enabled == ('Root.zip',)
    assert manager.resolve(['Root', 'Lib']).selection.enabled == ('Root.zip', 'One.zip')
    assert manager.resolve(['Root', 'Other']).selection.enabled == (
        'Root.zip',
        'Other.zip',
        'One.zip',
    )
    (issue,) = manager.resolve('Root', keep_enabled='Two.zip').issues
    assert issue.kind == 'version' and issue.optional


def test_recursive_selection_reports_all_missing_branches_and_conflicts() -> None:
    manager = ModManager(
        [
            _mod('Root', 'A', 'Missing', 'B'),
            _mod('A', 'Absent', 'Dep@2.0'),
            _mod('B', 'NotInstalled'),
            _mod('Dep'),
        ]
    )
    plan = manager.resolve(['Root'])
    assert {i.spec.name for i in plan.issues if i.kind == 'missing'} == {
        'Absent',
        'Missing',
        'NotInstalled',
    }
    assert any(i.kind == 'version' and i.name == 'A' for i in plan.issues)
    assert plan.selection.enabled == ('Root.zip', 'A.zip', 'B.zip')


def test_recursive_disable_and_removal_protect_shared_and_disabled_consumers() -> None:
    mods = [
        _mod('Root', 'Left', 'Right', 'Shared', optional=('Opt',)),
        _mod('Left', 'Bottom'),
        _mod('Right', 'Bottom'),
        _mod('Bottom'),
        _mod('Shared', 'Core'),
        _mod('Core'),
        _mod('Opt'),
        _mod('Other', 'Shared'),
        _mod('Off', 'Bottom'),
    ]
    manager = ModManager(mods, disabled=['Off.zip'])
    plan = manager.disable(['Root.zip'], recursive=True)
    assert plan.changes.to_disable == ('Root.zip', 'Left.zip', 'Right.zip', 'Bottom.zip')
    assert not plan.issues
    assert manager.disable(['Root.zip']).changes.to_disable == ('Root.zip',)
    assert manager.remove(['Root.zip']).impact.orphaned == ('Left.zip', 'Right.zip')
    assert manager.remove(['Root.zip', 'Off.zip']).impact.orphaned == (
        'Left.zip',
        'Right.zip',
        'Bottom.zip',
    )
    assert manager.remove(['Core.zip']).impact.affected == ('Root.zip', 'Shared.zip', 'Other.zip')
    assert manager.disable(['Core.zip'], dependents=True, recursive=True).selection.enabled == (
        'Opt.zip',
    )


def test_resolver_scales_past_default_round_limit() -> None:
    mods = [_mod(f'P{i}', f'P{i + 1}') for i in range(120)] + [_mod('P120')]
    manager = ModManager(mods)
    assert manager.resolve(['P0']).selection.enabled == tuple(m.filename for m in mods)
    assert not manager.disable(['P0.zip'], recursive=True).selection.enabled


def test_resolve_separates_module_targets_from_filenames() -> None:
    manager = ModManager([_mod('A', file='B'), _mod('B', file='Other.zip')])
    assert manager.resolve('B').selection.enabled == ('Other.zip',)
    assert manager.resolve(keep_enabled='B').selection.enabled == ('B',)
    with pytest.raises(TypeError, match='keep_enabled'):
        manager.resolve(PurePosixPath('B'))  # pyright: ignore[reportArgumentType]
    with pytest.raises(TypeError, match='keep_enabled'):
        manager.resolve(['B', PurePosixPath('B')])  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match='Unknown'):
        manager.resolve('Other.zip')
    with pytest.raises(ValueError, match='Unknown'):
        manager.remove('subdir/Other.zip')
    assert manager.resolve().selection.disabled == ('B', 'Other.zip')


def test_mod_operations_accept_selection_filenames_even_when_a_module_shares_one() -> None:
    manager = ModManager(
        [_mod('First', file='Pack'), _mod('Pack', file='Other.zip'), _mod('User', 'First')],
        disabled='Other.zip',
    )
    enabled = manager.selection.enabled
    assert manager.disable(enabled).changes.to_disable == enabled
    assert manager.remove(enabled).removed == enabled
    assert manager.disable_impact('Pack').affected == ('User.zip',)
    assert manager.removal_impact('Pack').affected == ('User.zip',)
    assert manager.enable(manager.selection.disabled).changes.to_enable == ('Other.zip',)
    off = manager.with_selection(manager.disable(enabled).selection)
    assert off.enable('Pack', recursive=True).selection.enabled == ('Pack',)
    assert off.resolve('Pack').selection.enabled == ('Other.zip',)
    for operation in (
        manager.enable,
        manager.disable,
        manager.remove,
        manager.disable_impact,
        manager.removal_impact,
    ):
        with pytest.raises(ValueError, match='Unknown Mod filename'):
            operation('First')
    with pytest.raises(ValueError, match='Unknown Mod filename'):
        manager.enable(['Pack', 'First'], recursive=True)


def test_module_names_are_literal_even_with_cli_prefixes() -> None:
    manager = ModManager(
        [
            _mod('namespace:A', file='One.zip'),
            _mod('file:One.zip', file='Two.zip'),
            _mod('name:namespace:A', 'file:One.zip', file='Three.zip'),
        ]
    )
    assert manager.resolve('namespace:A').selection.enabled == ('One.zip',)
    assert manager.resolve('name:namespace:A').selection.enabled == ('Two.zip', 'Three.zip')
    assert manager.resolve('file:One.zip').selection.enabled == ('Two.zip',)
    assert manager.resolve(keep_enabled='One.zip').selection.enabled == ('One.zip',)
    assert manager.disable('Two.zip').changes.to_disable == ('Two.zip',)
    assert manager.remove('Three.zip').removed == ('Three.zip',)
    assert next(manager.graph.iter_dependents('file:One.zip')).metadata.name == 'name:namespace:A'
    assert not list(manager.graph.iter_dependents('file:Absent.zip'))


def test_earlier_delayed_duplicate_can_lose_or_remain_blocked() -> None:
    first = _mod('A', 'B', file='A1.zip', version='1.2')
    second = _mod('A', file='A2.zip')
    consumer = _mod('B', 'A')
    result = resolve_mod_loading([first, consumer, second])
    assert result.mods == (second, consumer)
    assert result.duplicates[0].filename == 'A1.zip'
    assert result.providers['A'].filename == 'A2.zip'
    assert not result.issues
    manager = ModManager([first, consumer, second])
    plan = manager.resolve(['B'])
    assert plan.selection.enabled == ('B.zip', 'A2.zip')
    assert not plan.issues
    still_delayed = ModManager([first, second]).check()
    (issue,) = still_delayed.issues
    assert issue.kind == 'missing' and issue.filename == 'A1.zip'


def test_dependency_keeps_the_declared_spec_when_interpreting_aliases() -> None:
    spec = ModuleSpec(name='API', version=Version('1.5'))
    metadata = ModuleMeta(name='Consumer', dependencies=(spec, spec), optional_dependencies=(spec,))
    first, second, optional = iter_deps(metadata)
    assert first == Dependency(spec, 'Everest', False)
    assert second == Dependency(spec, 'API', False)
    assert optional == Dependency(spec, 'API', True)
    assert first.spec is second.spec is optional.spec is spec
    assert first.is_builtin and not second.is_builtin


def test_engine_versions_aliases_and_unchanged_raw_declarations() -> None:
    api = _mod('Legacy', 'API@1.7', 'Celeste@1.4')
    modern = _mod('Modern', 'EverestCore@1.5')
    regular = _mod('Regular', 'Everest@1.6', 'API')
    versions = BuiltinVersions(game=Version('1.3'), mod_loader=Version('1.4'))
    manager = ModManager([api, modern, regular], builtin_versions=versions)
    plan = manager.resolve(['Legacy', 'Modern', 'Regular'])
    assert [(i.kind, i.spec.name if isinstance(i, DepIssue) else None) for i in plan.issues] == [
        ('version', 'API'),
        ('version', 'Celeste'),
        ('version', 'EverestCore'),
        ('version', 'Everest'),
        ('missing', 'API'),
    ]
    assert isinstance(plan.issues[0], IncompatibleDep)
    assert plan.issues[0].builtin_version == versions.mod_loader
    assert api.primary.dependencies[0].name == 'API'
    assert not ModManager([api, modern]).check().issues
    assert not resolve_mod_loading([api, modern], builtin_versions=versions).mods


@pytest.mark.parametrize('core', ['API', 'Everest', 'EverestCore'])
def test_api_after_a_core_dependency_binds_to_an_ordinary_mod(core: str) -> None:
    consumer = _mod('Consumer', 'Celeste', f'{core}@1.5', 'API@2.0')
    api = _mod('API', version='2.1')
    manager = ModManager(
        [consumer, api], builtin_versions=BuiltinVersions(mod_loader=Version('1.6'))
    )
    view = manager.inspect()
    (provider,) = view.providers('Consumer')
    _, engine, ordinary = view.dependencies(provider)
    assert engine.spec.name == core and engine.name == 'Everest'
    assert engine.current_version == Version('1.6') and engine.selected is None
    assert ordinary.name == 'API' and ordinary.selected == view.providers('API')[0]
    plan = manager.resolve('Consumer')
    assert plan.can_apply() and plan.loading.mods == (api, consumer)


def test_optional_api_is_an_ordinary_dependency_even_without_a_required_core() -> None:
    consumer = _mod('Consumer', optional=('API@2.0',))
    api = _mod('API', version='1.0')
    manager = ModManager(
        [consumer, api], builtin_versions=BuiltinVersions(mod_loader=Version('2.0'))
    )
    view = manager.inspect()
    (status,) = view.dependencies(view.providers('Consumer')[0])
    assert status.optional and status.name == 'API' and status.state == 'version'
    assert manager.resolve('Consumer').can_apply()
    assert not manager.resolve(['Consumer', 'API']).can_apply()


def test_engine_version_and_existing_optional_constraints_affect_candidate_choice() -> None:
    root = _mod('Root', optional=('Helper@1.2',))
    modern = _mod('Helper', file='Modern.zip', version='2.0')
    recent = _mod('Helper', 'Everest@1.8', file='Recent.zip', version='1.5')
    old = _mod('Helper', 'Everest@1.5', file='Old.zip', version='1.2')
    manager = ModManager(
        [root, modern, recent, old],
        disabled=['Modern.zip', 'Recent.zip', 'Old.zip'],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    plan = manager.resolve('Helper', incremental=True)
    assert plan.changes.to_enable == ('Old.zip',)
    assert not plan.issues


def test_removing_one_compatible_duplicate_keeps_consumers_and_reports_true_absence() -> None:
    manager = ModManager(
        [
            _mod('Helper', file='First.zip'),
            _mod('Helper', file='Second.zip'),
            _mod('Root', 'Helper'),
        ]
    )
    assert not manager.remove('First.zip').impact.affected
    assert manager.disable('First.zip', dependents=True).changes.to_disable == ('First.zip',)
    absent = manager.remove(['First.zip', 'Second.zip'])
    assert absent.impact.affected == ('Root.zip',)
    assert absent.issues[0].kind == 'missing'
    assert absent.removed == ('First.zip', 'Second.zip')
    assert not absent.selection.disabled


def test_optional_everest_core_checks_alias_then_original_name() -> None:
    waiting = _mod('First', optional=('EverestCore@1.8',))
    other = _mod('Second')
    result = resolve_mod_loading(
        [waiting, other], builtin_versions=BuiltinVersions(mod_loader=Version('1.6'))
    )
    assert result.mods == (other, waiting)
    assert not result.issues


@pytest.mark.parametrize('version', ['1.6', '1.8'])
@pytest.mark.parametrize('delayed', [False, True])
def test_optional_core_version_uses_engine_even_with_a_registered_namesake(
    version: str, delayed: bool
) -> None:
    consumer = _mod('Consumer', optional=('EverestCore@1.7',))
    namesake = _mod('EverestCore', version='1.9', optional=('Absent',) if delayed else ())
    engine = Version(version)
    manager = ModManager([consumer, namesake], builtin_versions=BuiltinVersions(mod_loader=engine))
    view = manager.inspect()
    (status,) = view.dependencies(view.providers('Consumer')[0])
    assert status.spec.name == 'EverestCore' and status.name == 'Everest'
    assert status.current_version == engine and status.selected is None
    assert manager.resolve('Consumer').can_apply()
    if version == '1.8':
        assert status.state == 'satisfied' and not view.issues
        assert view.check.loading.mods == (consumer, namesake)
    else:
        assert status.state == 'version'
        assert view.check.loading.mods == (namesake,)
        (issue,) = view.issues
        assert isinstance(issue, IncompatibleDep) and issue.optional
        assert issue.spec == status.spec and issue.builtin_version == engine
        assert not issue.providers and issue.selected is None
        assert not manager.resolve(['Consumer', 'EverestCore']).can_apply()


@pytest.mark.parametrize('alias', ['EverestCore', 'API'])
def test_transitive_wait_distinguishes_engine_alias_from_rewritten_api(alias: str) -> None:
    first = _mod('Winner', file='First', optional=('Delayed',))
    delayed = _mod('Delayed', f'{alias}@1.9')
    other = _mod('Winner', file='Second', optional=('Absent',))
    namesake = _mod(alias, optional=('Absent',))
    result = resolve_mod_loading(
        [first, delayed, other, namesake],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    winner = other if alias == 'EverestCore' else first
    assert result.providers['Winner'].filename == winner.filename
    assert result.mods == (winner, namesake)
    assert result.issues[0].required[0].spec.name == alias


def test_optional_core_only_checks_for_a_namesake_at_registration() -> None:
    consumer = _mod('Consumer', optional=('EverestCore@1.7',))
    namesake = _mod('EverestCore', 'Consumer')
    manager = ModManager(
        [consumer, namesake], builtin_versions=BuiltinVersions(mod_loader=Version('1.6'))
    )
    plan = manager.resolve(['Consumer', 'EverestCore'])
    assert plan.can_apply() and plan.loading.mods == (consumer, namesake)


def test_declared_edges_retain_order_first_occurrence_and_disabled_alternatives() -> None:
    root = _mod('Root', 'Lib@2.0', 'Absent', 'API', optional=('Extra',))
    bundle = ModSnapshot(
        mod=LocalMod('Bundle.zip'),
        is_archive=True,
        manifest=(
            ModuleMeta(name='Lib', dependencies=(_dep('Nested'), _dep('Nested'))),
            ModuleMeta(name='Sibling', dependencies=(_dep('Unrelated'),)),
        ),
    )
    alternative = _mod('Lib', 'Next', file='New.zip', version='2.0')
    manager = ModManager([root, bundle, alternative], disabled=['New.zip'])
    assert [p.filename for p in manager.graph.providers('Lib')] == ['Bundle.zip', 'New.zip']
    assert not manager.graph.providers('lib')
    declarations = list(manager.graph.iter_dependencies(['Root', 'Lib'], recursive=True))
    assert [(d.provider.filename, d.spec.name) for d in declarations] == [
        ('Root.zip', 'Lib'),
        ('Bundle.zip', 'Nested'),
        ('New.zip', 'Next'),
        ('Root.zip', 'Absent'),
        ('Root.zip', 'API'),
    ]
    assert declarations[0].spec is root.primary.dependencies[0]
    assert declarations[1].provider.mod is bundle and declarations[1].metadata is bundle.manifest[0]
    assert len(bundle.manifest[0].dependencies) == 2
    assert declarations[1].spec is bundle.manifest[0].dependencies[0]
    assert [d.spec.name for d in manager.graph.iter_dependencies(bundle)] == [
        'Nested',
        'Unrelated',
    ]
    assert list(manager.graph.iter_dependencies('Lib')) == declarations[1:3]
    assert list(manager.graph.iter_dependents(bundle.module_names)) == [declarations[0]]
    assert list(manager.graph.iter_dependencies('Root', include_optional=True))[-1].optional
    assert list(manager.graph.iter_dependents('Absent')) == [declarations[3]]
    assert next(manager.graph.iter_dependents('absent'), None) is None
    assert list(manager.graph.iter_dependents('Nested', recursive=True)) == [
        declarations[1],
        declarations[0],
    ]
    with pytest.raises(ValueError, match='does not belong'):
        tuple(manager.graph.iter_dependencies(bundle.model_copy()))


def test_declaration_equality_preserves_provider_version_and_optionality() -> None:
    first = _dep('B@01.2-preview')
    same = _dep('B@1.2')
    other = _dep('B@1.2.0')
    metadata = ModuleMeta(
        name='A', dependencies=(first, same, other), optional_dependencies=(same, first)
    )
    bundle = ModInfo(mod=LocalMod('Bundle.zip'), is_archive=True, manifest=(metadata, metadata))
    graph = DepGraph([bundle, _mod('A', 'B@1.2')])
    left, right, alternative = graph.providers('A')
    expected = [
        DepDecl(provider, dep, optional)
        for provider in (left, right)
        for dep, optional in ((first, False), (other, False), (same, True))
    ]
    expected.append(DepDecl(alternative, same, False))
    forward = list(graph.iter_dependencies('A', include_optional=True))
    reverse = list(graph.iter_dependents('B', include_optional=True))
    assert forward == reverse == expected
    assert forward[0].spec is first and reverse[2].spec is same


def test_graph_consumes_iterators_in_order_and_reuses_existing_declarations() -> None:
    mods = [_mod('Map', 'Helper'), _mod('Helper')]
    graph = DepGraph(iter(mods))
    declaration = next(graph.iter_dependencies(mods[0]))
    assert DepGraph(graph) is graph
    manager = ModManager(graph, disabled='Helper.zip')
    assert manager.graph is graph
    assert next(manager.graph.iter_dependents('Helper')) is declaration
    assert manager.selection.enabled == ('Map.zip',)

    other = ModManager(reversed(mods))
    assert other.selection.enabled == ('Helper.zip', 'Map.zip')
    assert next(other.graph.iter_dependencies('Map')).provider.mod is mods[0]
    with pytest.raises(ValueError, match='Duplicate physical filename'):
        DepGraph(iter((mods[0], mods[0])))


def test_shared_graph_exposes_read_only_indexes_independent_of_its_input() -> None:
    mod = _mod('Map', 'Helper')
    mods = [mod]
    graph = DepGraph(mods)
    mods.clear()
    assert graph.mods['Map.zip'] is mod
    assert graph.by_name['Map'] == tuple(mod.iter_providers())
    with pytest.raises(TypeError):
        graph.mods['Other.zip'] = mod  # pyright: ignore[reportIndexIssue]
    with pytest.raises(TypeError):
        graph.by_name['Map'] = ()  # pyright: ignore[reportIndexIssue]
    with pytest.raises(AttributeError):
        graph.mods = {}  # pyright: ignore[reportAttributeAccessIssue]


def test_each_declaration_query_has_its_own_cursor() -> None:
    graph = DepGraph([_mod('Map', 'Helper', 'Other'), _mod('Helper')])
    forward = graph.iter_dependencies('Map')
    helper = next(forward)
    assert next(graph.iter_dependents('Helper')) is helper
    assert next(graph.iter_dependencies('Map')) is helper
    assert [item.spec.name for item in forward] == ['Other']


def test_declaration_cycles_expand_each_occurrence_once_even_with_multiple_roots() -> None:
    mods = [_mod('A', 'B', optional=('C',)), _mod('B', 'A'), _mod('C', 'A')]
    manager = ModManager(mods, disabled=['C.zip'])
    forward = manager.graph.iter_dependencies('A', recursive=True)
    assert [d.spec.name for d in forward] == ['B', 'A']
    all_edges = list(
        manager.graph.iter_dependencies(['A', 'B'], recursive=True, include_optional=True)
    )
    assert [d.spec.name for d in all_edges] == ['B', 'A', 'C', 'A']
    assert next(manager.graph.iter_dependents('C'), None) is None
    reverse = list(manager.graph.iter_dependents(['C', 'A'], recursive=True, include_optional=True))
    assert len(reverse) == len(set(reverse)) == 4
    assert set(reverse) == set(all_edges)


def test_declaration_queries_are_iterative_and_do_not_require_loading() -> None:
    mods = [_mod(f'P{i}', f'P{i + 1}') for i in range(1200)]
    graph = DepGraph(mods)
    declarations = tuple(graph.iter_dependencies(mods[0], recursive=True))
    assert len(declarations) == 1200
    assert tuple(graph.iter_dependents('P1200', recursive=True)) == declarations[::-1]


def test_queries_and_impacts_do_not_call_loader_or_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from berries.game.mods.management import manager as manager_module

    manager = ModManager(
        [_mod('A', 'Helper'), _mod('Helper'), _mod('Off', 'Helper')], disabled=['Off.zip']
    )
    monkeypatch.delattr(manager_module, 'resolve_mod_loading')
    monkeypatch.delattr(manager_module, 'select_mods')
    assert next(manager.graph.iter_dependencies('A')).spec.name == 'Helper'
    assert len(list(manager.graph.iter_dependents('Helper'))) == 2
    disabled = manager.disable_impact('A.zip')
    assert disabled.affected == ()
    assert disabled.orphan_consumers == {'Helper.zip': ('A.zip',)}
    removed = manager.removal_impact('A.zip')
    assert removed.affected == ()
    assert removed.orphan_consumers == {}
    assert manager.removal_impact('Helper.zip').affected == ('A.zip', 'Off.zip')


def test_operation_results_separate_selection_switches_and_removal() -> None:
    root, helper = _mod('Root', 'Helper'), _mod('Helper')
    manager = ModManager([root, helper, _mod('Unused')], disabled=['Unused.zip'])
    check = manager.check()
    assert isinstance(check, ModCheck)
    assert check.selection == ModSelection(('Root.zip', 'Helper.zip'), ('Unused.zip',))
    assert check.loading.mods == (helper, root)
    assert not hasattr(check, 'changes')
    plan = manager.enable('Unused.zip')
    assert isinstance(plan, ModEnablePlan) and not hasattr(plan, 'impact')
    assert plan.changes == ModChanges(('Unused.zip',), ())
    assert manager.enable('Unused.zip', recursive=True) == plan
    resolved = manager.resolve('Unused')
    assert resolved.changes.to_disable == ('Root.zip', 'Helper.zip')
    switch = manager.disable(iter(['Helper.zip']), dependents=True)
    assert isinstance(switch, ModDisablePlan)
    assert switch.impact == manager.disable_impact(['Helper.zip'], dependents=True)
    assert switch.changes == ModChanges((), ('Root.zip', 'Helper.zip'))
    removal = manager.remove('Helper.zip')
    assert isinstance(removal, ModRemoval)
    assert removal.impact == manager.removal_impact('Helper.zip')
    assert isinstance(removal, ModDisablePlan)
    assert removal.removed == ('Helper.zip',)
    assert removal.changes == ModChanges((), ())
    assert removal.issues[0].kind == 'missing'
    for result in (resolved, plan, switch, removal):
        assert isinstance(result, ModPlan) and isinstance(result, ModCheck)
        assert result.changes == result.selection.changes_from(check.selection)
        assert not hasattr(result, 'check')
    assert resolved.loading.mods == (manager.mods['Unused.zip'],)
    assert plan.loading.mods == (helper, root, manager.mods['Unused.zip'])
    assert not switch.loading.mods
    assert not removal.loading.mods
    assert manager.selection == check.selection
    assert manager.check() == check


def test_removal_and_disable_assess_different_scopes_and_provider_states() -> None:
    manager = ModManager(
        [_mod('Active', 'Lib'), _mod('Off', 'Lib'), _mod('Lib')], disabled=['Off.zip']
    )
    disable = manager.disable('Lib.zip')
    remove = manager.remove('Lib.zip')
    assert disable.impact.affected == ('Active.zip',)
    assert remove.impact.affected == ('Active.zip', 'Off.zip')
    assert disable.selection.disabled == ('Off.zip', 'Lib.zip')
    assert remove.selection.disabled == ('Off.zip',)
    assert disable.issues[0].kind == 'disabled'
    assert remove.issues[0].kind == 'missing'
    assert disable.changes.to_disable == ('Lib.zip',)
    assert not remove.changes.to_disable
    for plan in (disable, remove):
        assert not plan.can_apply()
        assert plan.can_apply(allow_issues=True)


def test_selection_membership_and_changes_preserve_discovery_order_across_inventories() -> None:
    original = ModSelection(('Y', 'Removed', 'B'), ('Z', 'A'))
    current = ModSelection(('Z', 'Added', 'A'), ('Y', 'B'))
    assert original.enabled_set == {'Y', 'Removed', 'B'}
    assert original.disabled_set == {'Z', 'A'}
    assert current.changes_from(original) == ModChanges(('Z', 'A'), ('Y', 'B'))
    assert original.changes_from(current) == ModChanges(('Y', 'B'), ('Z', 'A'))


def test_selection_is_a_read_only_baseline_shared_with_the_checked_plan() -> None:
    manager = ModManager([_mod('A'), _mod('B', 'A')], disabled=['B.zip'])
    plan = manager.enable('B.zip')
    with pytest.raises(AttributeError):
        manager.selection = plan.selection  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(AttributeError):
        manager.graph = DepGraph([])  # pyright: ignore[reportAttributeAccessIssue]
    both = manager.with_selection(plan.selection)
    assert both.graph is manager.graph
    check = both.check()
    assert check.selection == plan.selection and check.loading == plan.loading
    assert check.issues == plan.issues
    assert both.enable('A.zip').changes == ModChanges((), ())
    assert both.disable('A.zip').impact.affected == ('B.zip',)
    assert manager.selection.enabled == ('A.zip',)
    for invalid in (
        ModSelection(('A.zip',), ()),
        ModSelection(('A.zip',), ('A.zip', 'B.zip')),
        ModSelection(('A.zip', 'C.zip'), ('B.zip',)),
        ModSelection(('B.zip', 'A.zip'), ()),
        ModSelection(('A.zip',), ('B.zip', 'B.zip')),
        ModSelection((), ('B.zip', 'A.zip')),
    ):
        with pytest.raises(ValueError, match='partition'):
            manager.with_selection(invalid)


@pytest.mark.parametrize('roots', [('Root', 'Other'), ('Other', 'Root')])
def test_failure_keeps_independent_branches_strict(roots: tuple[str, str]) -> None:
    manager = ModManager(
        [
            _mod('Root', 'H'),
            _mod('H', file='Good.zip'),
            _mod('H', 'NotInstalled', version='1.1', file='Broken.zip'),
            _mod('Other', 'Missing'),
        ]
    )
    plan = manager.resolve(roots)
    assert plan.selection.enabled == ('Root.zip', 'Good.zip', 'Other.zip')
    assert [(i.name, i.kind) for i in plan.issues] == [('Other', 'missing')]
    (conflict,) = plan.resolution_issues
    assert isinstance(conflict, ResolutionConflict)
    assert [(r.name, r.source and r.source.name) for r in conflict.requirements] == [
        ('Other', None),
        ('Missing', 'Other'),
    ]


def test_conflicting_requirements_retain_sources_versions_and_pins() -> None:
    manager = ModManager(
        [
            _mod('X', 'Lib@1.0'),
            _mod('Y', 'Lib@2.0'),
            _mod('Lib', file='One.zip'),
            _mod('Lib', version='2.0', file='Two.zip'),
        ],
        disabled=['X.zip', 'Y.zip', 'Two.zip'],
    )
    (conflict,) = manager.resolve(['X', 'Y']).resolution_issues
    assert isinstance(conflict, ResolutionConflict)
    assert not any(r.fixed for r in conflict.requirements)
    assert [(r.name, r.source and r.source.name, r.spec) for r in conflict.requirements] == [
        ('X', None, None),
        ('Y', None, None),
        ('Lib', 'X', _dep('Lib@1.0')),
        ('Lib', 'Y', _dep('Lib@2.0')),
    ]
    (pair,) = conflict.duplicates
    assert {pair.left, pair.right} == set(manager.graph.providers('Lib'))
    (conflict,) = manager.resolve(keep_enabled=['One.zip', 'Two.zip']).resolution_issues
    assert isinstance(conflict, ResolutionConflict)
    assert {r.filename for r in conflict.requirements} == {'One.zip', 'Two.zip'}
    (conflict,) = manager.enable('Y.zip', recursive=True).resolution_issues
    assert isinstance(conflict, ResolutionConflict)
    assert [r.filename for r in conflict.requirements if r.fixed] == ['One.zip']


def test_existing_optional_provider_does_not_expand_the_activation() -> None:
    manager = ModManager(
        [
            _mod('App', optional=('O',)),
            _mod('O', 'H'),
            _mod('H'),
        ],
        disabled=['App.zip', 'H.zip'],
    )
    plan = manager.enable('App.zip', recursive=True)
    assert not plan.resolution_issues
    assert plan.changes.to_enable == ('App.zip',)
    assert manager.enable(['App.zip', 'O.zip'], recursive=True).changes.to_enable == (
        'App.zip',
        'H.zip',
    )
    manager = ModManager(
        [
            _mod('App', optional=('O@2.0',), file='Bad.zip', version='1.1'),
            _mod('App', optional=('O',), file='Good.zip'),
            _mod('O'),
        ],
        disabled=['Bad.zip', 'Good.zip'],
    )
    assert manager.resolve('App', incremental=True).changes.to_enable == ('Good.zip',)
    pinned = manager.enable('Bad.zip', recursive=True)
    assert not pinned.can_apply(allow_issues=True)
    assert 'Good.zip' not in pinned.selection.enabled


def test_resolver_can_backtrack_on_either_side_of_a_required_cycle() -> None:
    manager = ModManager(
        [
            _mod('Map', 'A'),
            _mod('A', 'B', version='1.1', file='NewA.zip'),
            _mod('A', file='OldA.zip'),
            _mod('B', 'A', version='1.1', file='NewB.zip'),
            _mod('B', file='OldB.zip'),
        ]
    )
    for target, alternative in [('NewA.zip', 'OldB.zip'), ('NewB.zip', 'OldA.zip')]:
        plan = manager.resolve('Map', keep_enabled=target)
        assert not plan.resolution_issues and not plan.issues
        assert alternative in plan.selection.enabled
    assert not manager.resolve('Map').issues


@pytest.mark.parametrize('collision', ['A', 'Everest', 'Celeste'])
def test_resolver_avoids_impossible_sibling_names(collision: str) -> None:
    bad = ModSnapshot(
        mod=LocalMod('Bad.zip'),
        is_archive=True,
        manifest=(
            ModuleMeta(name='A', version=Version('1.1')),
            ModuleMeta(name=collision),
        ),
    )
    plan = ModManager([bad, _mod('A')]).resolve('A')
    assert plan.selection.enabled == ('A.zip',)
    assert not plan.resolution_issues and not plan.issues


def test_cycle_requires_a_path_back_to_the_same_manifest_entry() -> None:
    manager = ModManager(
        [
            _mod('A', 'B', file='A1.zip'),
            _mod('B', 'A@2.0'),
            _mod('A', 'Missing', file='A2.zip', version='2.0'),
        ]
    )
    assert [(i.filename, i.kind) for i in manager.check().issues] == [
        ('A1.zip', 'blocked'),
        ('B.zip', 'blocked'),
        ('A2.zip', 'missing'),
    ]


def test_diagnose_classifies_only_edges_inside_each_blocked_component_as_cyclic() -> None:
    manager = ModManager(
        [
            _mod('Root', 'A'),
            _mod('A', 'B', 'C'),
            _mod('B', 'A'),
            _mod('C', 'D'),
            _mod('D', 'C', 'Missing'),
            _mod('Self', 'Self'),
        ]
    )
    assert [
        (i.name, i.spec.name, i.kind) for i in manager.check().issues if isinstance(i, DepIssue)
    ] == [
        ('Root', 'A', 'blocked'),
        ('A', 'B', 'cycle'),
        ('A', 'C', 'blocked'),
        ('B', 'A', 'cycle'),
        ('C', 'D', 'cycle'),
        ('D', 'C', 'cycle'),
        ('D', 'Missing', 'missing'),
        ('Self', 'Self', 'cycle'),
    ]


def test_deep_blocked_chain_enters_a_cycle_without_recursion() -> None:
    mods = [_mod(f'P{i}', f'P{i + 1}') for i in range(1500)]
    mods.append(_mod('P1500', 'P1499'))
    issues = ModManager(mods).check().issues
    assert len(issues) == len(mods)
    assert all(issue.kind == 'blocked' for issue in issues[:-2])
    assert [(issue.name, issue.kind) for issue in issues[-2:]] == [
        ('P1499', 'cycle'),
        ('P1500', 'cycle'),
    ]


def test_provider_repr_identifies_the_selected_manifest_entry() -> None:
    bundle = ModInfo(
        mod=LocalMod('Bundle.zip'),
        manifest=(ModuleMeta(name='Main'), ModuleMeta(name='Helper')),
        is_archive=True,
    )
    assert repr(Provider(bundle, 1)) == "<Provider filename='Bundle.zip' index=1 name='Helper'>"


def test_provider_hash_uses_position_but_equality_includes_metadata() -> None:
    first = Provider(_mod('First', file='Pack.zip'), 0)
    changed = Provider(_mod('Changed', file='Pack.zip'), 0)
    assert hash(first) == hash(changed)
    assert first != changed and len({first, changed}) == 2


def test_provider_identity_ignores_other_entries_and_scanned_content() -> None:
    item = ModuleMeta(name='Same')
    mod = LocalMod('Bundle.zip')
    info = ModInfo(mod=mod, manifest=(item,), is_archive=True)
    snapshot = ModSnapshot(
        mod=mod, manifest=(item, ModuleMeta(name='Other')), is_archive=True, collab_id='Example'
    )
    provider = next(snapshot.iter_providers())
    assert provider.mod is snapshot
    assert provider.metadata is snapshot.manifest[0]
    assert {provider, Provider(info, 0)} == {provider}
    assert provider != Provider(snapshot, 1)
    assert resolve_mod_loading([snapshot]).providers['Same'].mod is snapshot
    for index in (-1, 1):
        with pytest.raises(IndexError):
            Provider(info, index)


def test_identical_manifest_entries_keep_distinct_registration_identities() -> None:
    item = ModuleMeta(name='A')
    mod = ModSnapshot(mod=LocalMod('A.zip'), is_archive=True, manifest=(item, item))
    check = ModManager([mod]).check()
    (issue,) = check.issues
    assert isinstance(issue, DuplicateName)
    assert issue.selected == issue.providers[0] == check.loading.providers['A']
    assert issue.source == issue.providers[1] == check.loading.duplicates[0]
    assert issue.source != issue.selected and issue.source.index == 1
    assert not hasattr(issue, 'spec')


def test_many_overlapping_roots_emit_each_declaration_once_from_the_graph() -> None:
    mods = [_mod(f'P{i}', f'P{i + 1}') for i in range(300)]
    graph = DepGraph(mods)
    declarations = graph.iter_dependencies((f'P{i}' for i in range(300)), recursive=True)
    assert iter(declarations) is declarations
    forward = list(declarations)
    dependents = graph.iter_dependents((f'P{i}' for i in range(300, 0, -1)), recursive=True)
    assert iter(dependents) is dependents
    reverse = list(dependents)
    assert len(forward) == len(set(forward)) == 300
    assert reverse == forward[::-1]
    assert list(graph.iter_dependencies([mods[0], 'P0', mods[1]])) == forward[:2]


def test_switch_eligibility_distinguishes_load_issues_from_unsolved_requirements() -> None:
    manager = ModManager([_mod('Root', 'Missing')], disabled=['Root.zip'])
    direct = manager.enable('Root.zip')
    assert not direct.can_apply() and direct.can_apply(allow_issues=True)
    assert manager.disable('Root.zip').can_apply()
    for plan in (manager.resolve('Root'), manager.enable('Root.zip', recursive=True)):
        assert not plan.can_apply() and not plan.can_apply(allow_issues=True)
