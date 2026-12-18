"""Dependency planning against physical packages, followed by Everest loading."""

from collections.abc import Callable, Iterator

import pytest

from berries.game.everest import Dependency, ModMetadata, Version
from berries.game.mod_scan import ScannedMod
from berries.game.mods import (
    DepDeclaration,
    DepGraph,
    DepImpact,
    DepIssue,
    DuplicateName,
    IncompatibleDep,
    LocalMod,
    ModChanges,
    ModCheck,
    ModDisablePlan,
    ModEnablePlan,
    ModManager,
    ModPlan,
    ModRemoval,
    ModSelection,
    Provider,
    ResolutionConflict,
    resolve_mod_loading,
)
from test_support.mod_factory import make_scanned_mod


def _dep(value: str) -> Dependency:
    name, _, version = value.partition('@')
    return Dependency(name=name, version=Version.parse(version) if version else None)


def _mod(
    name: str,
    *required: str,
    optional: tuple[str, ...] = (),
    file: str | None = None,
    version: str = '1.0',
) -> ScannedMod:
    return make_scanned_mod(
        path=file or f'{name}.zip',
        metadata_name=name,
        metadata_version=version,
        dependencies=[_dep(item) for item in required],
        optional_dependencies=[_dep(item) for item in optional],
    )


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
    assert result.issues[0].optional[0].loaded is bad.primary_metadata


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
    assert [
        (i.name, i.kind, i.dependency.name if isinstance(i, DepIssue) else None) for i in issues
    ] == [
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
    assert issues[-1].dependency == _dep('Old@2.0')
    assert [i.kind for i in manager.resolve(['B']).issues] == ['cycle', 'cycle']


def test_recursive_selection_resolves_versions_and_pins_multi_entry_packages() -> None:
    bundle = ScannedMod(
        mod=LocalMod('Pack.zip'),
        is_archive=True,
        manifest=(
            ModMetadata(name='Main', dependencies=(_dep('Engine@2.0'),)),
            ModMetadata(name='Inner', dependencies=(_dep('Leaf'), _dep('Main'))),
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
    assert type(plan) is ModPlan
    enabled = manager.enable(['Root'], recursive=True)
    assert enabled == ModEnablePlan(plan.check, plan.changes)
    assert manager.resolve(['Inner']).selection.enabled == ('Pack.zip', 'Good.zip', 'Leaf.zip')
    assert manager.enable(['Inner']).changes.to_enable == ('Pack.zip',)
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
    assert not manager.resolve(['A', 'B', 'Dev.zip']).issues
    assert manager.resolve(['file:Short.zip', 'B']).issues[0].kind == 'version'
    assert manager.check().issues[0].kind == 'duplicate'
    with pytest.raises(ValueError, match='Multiple providers'):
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
    (issue,) = manager.resolve(['Root', 'Two.zip']).issues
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
    assert {i.dependency.name for i in plan.issues if i.kind == 'missing'} == {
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
    plan = manager.disable(['Root'], recursive=True)
    assert plan.changes.to_disable == ('Root.zip', 'Left.zip', 'Right.zip', 'Bottom.zip')
    assert not plan.issues
    assert manager.disable(['Root']).changes.to_disable == ('Root.zip',)
    assert manager.remove(['Root']).impact.orphaned == ('Left.zip', 'Right.zip')
    assert manager.remove(['Root', 'Off']).impact.orphaned == (
        'Left.zip',
        'Right.zip',
        'Bottom.zip',
    )
    assert manager.remove(['Core']).impact.affected == ('Root.zip', 'Shared.zip', 'Other.zip')
    assert manager.disable(['Core'], dependents=True, recursive=True).selection.enabled == (
        'Opt.zip',
    )


def test_resolver_scales_past_default_round_limit() -> None:
    mods = [_mod(f'P{i}', f'P{i + 1}') for i in range(120)] + [_mod('P120')]
    manager = ModManager(mods)
    assert manager.resolve(['P0']).selection.enabled == tuple(m.filename for m in mods)
    assert not manager.disable(['P0'], recursive=True).selection.enabled


def test_selector_handles_name_filename_collision() -> None:
    manager = ModManager([_mod('A', file='B'), _mod('B', file='Other.zip')])
    with pytest.raises(ValueError, match='Ambiguous'):
        manager.resolve(['B'])
    assert manager.resolve(['name:B']).selection.enabled == ('Other.zip',)
    assert manager.resolve(['file:B']).selection.enabled == ('B',)
    assert manager.resolve([]).selection.disabled == ('B', 'Other.zip')


def test_selectors_strip_only_one_recognized_prefix() -> None:
    manager = ModManager(
        [
            _mod('namespace:A', file='One.zip'),
            _mod('file:One.zip', file='Two.zip'),
        ]
    )
    assert manager.resolve('namespace:A').selection.enabled == ('One.zip',)
    assert manager.resolve('name:namespace:A').selection.enabled == ('One.zip',)
    assert manager.resolve('name:file:One.zip').selection.enabled == ('Two.zip',)
    assert manager.resolve('file:One.zip').selection.enabled == ('One.zip',)
    with pytest.raises(ValueError, match='Unknown'):
        manager.iter_dependents('file:Absent.zip')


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


def test_engine_versions_aliases_and_unchanged_raw_declarations() -> None:
    api = _mod('Legacy', 'API@1.7', 'Celeste@1.4')
    modern = _mod('Modern', 'EverestCore@1.5')
    regular = _mod('Regular', 'Everest@1.6', 'API')
    versions = {'Everest': Version.parse('1.4'), 'Celeste': Version.parse('1.3')}
    manager = ModManager([api, modern, regular], builtin_versions=versions)
    plan = manager.resolve(['Legacy', 'Modern', 'Regular'])
    assert [
        (i.kind, i.dependency.name if isinstance(i, DepIssue) else None) for i in plan.issues
    ] == [
        ('version', 'API'),
        ('version', 'Celeste'),
        ('version', 'EverestCore'),
        ('version', 'Everest'),
        ('missing', 'API'),
    ]
    assert isinstance(plan.issues[0], IncompatibleDep)
    assert plan.issues[0].builtin_version == versions['Everest']
    assert api.primary_metadata.dependencies[0].name == 'API'
    assert not ModManager([api, modern]).check().issues
    assert not resolve_mod_loading([api, modern], builtin_versions=versions).mods


def test_engine_version_and_existing_optional_constraints_affect_candidate_choice() -> None:
    root = _mod('Root', optional=('Helper@1.2',))
    modern = _mod('Helper', file='Modern.zip', version='2.0')
    recent = _mod('Helper', 'Everest@1.8', file='Recent.zip', version='1.5')
    old = _mod('Helper', 'Everest@1.5', file='Old.zip', version='1.2')
    manager = ModManager(
        [root, modern, recent, old],
        disabled=['Modern.zip', 'Recent.zip', 'Old.zip'],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    plan = manager.enable(['Helper'], recursive=True)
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
    assert not manager.remove(['First.zip']).impact.affected
    assert manager.disable(['First.zip'], dependents=True).changes.to_disable == ('First.zip',)
    absent = manager.remove(['First.zip', 'Second.zip'])
    assert absent.impact.affected == ('Root.zip',)
    assert absent.issues[0].kind == 'missing'
    assert absent.removed == ('First.zip', 'Second.zip')
    assert not absent.selection.disabled


def test_optional_everest_core_checks_alias_then_original_name() -> None:
    waiting = _mod('First', optional=('EverestCore@1.8',))
    other = _mod('Second')
    result = resolve_mod_loading(
        [waiting, other], builtin_versions={'Everest': Version.parse('1.6')}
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
    engine = Version.parse(version)
    manager = ModManager([consumer, namesake], builtin_versions={'Everest': engine})
    view = manager.inspect()
    (status,) = view.dependencies(view.providers('Consumer')[0])
    assert status.dependency.name == 'EverestCore' and status.name == 'Everest'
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
        assert issue.dependency == status.dependency and issue.builtin_version == engine
        assert not issue.providers and issue.selected is None
        assert not manager.resolve(['Consumer', 'EverestCore']).can_apply()


def test_transitive_wait_follows_unsatisfied_required_engine_alias() -> None:
    first = _mod('Winner', file='First', optional=('Delayed',))
    delayed = _mod('Delayed', 'EverestCore@1.9')
    other = _mod('Winner', file='Second', optional=('Absent',))
    namesake = _mod('EverestCore', optional=('Absent',))
    result = resolve_mod_loading(
        [first, delayed, other, namesake], builtin_versions={'Everest': Version.parse('1.6')}
    )
    assert result.providers['Winner'].filename == 'Second'
    assert result.mods == (other, namesake)
    assert result.issues[0].required[0].dependency.name == 'EverestCore'


def test_optional_core_only_checks_for_a_namesake_at_registration() -> None:
    consumer = _mod('Consumer', optional=('EverestCore@1.7',))
    namesake = _mod('EverestCore', 'Consumer')
    manager = ModManager([consumer, namesake], builtin_versions={'Everest': Version.parse('1.6')})
    plan = manager.resolve(['Consumer', 'EverestCore'])
    assert plan.can_apply() and plan.check.loading.mods == (consumer, namesake)


def test_declared_edges_retain_order_raw_identity_and_disabled_alternatives() -> None:
    root = _mod('Root', 'Lib@2.0', 'Absent', 'API', optional=('Extra',))
    bundle = ScannedMod(
        mod=LocalMod('Bundle.zip'),
        is_archive=True,
        manifest=(
            ModMetadata(name='Lib', dependencies=(_dep('Nested'), _dep('Nested'))),
            ModMetadata(name='Sibling', dependencies=(_dep('Unrelated'),)),
        ),
    )
    alternative = _mod('Lib', 'Next', file='New.zip', version='2.0')
    manager = ModManager([root, bundle, alternative], disabled=['New.zip'])
    assert [p.filename for p in manager.graph.providers('Lib')] == ['Bundle.zip', 'New.zip']
    assert not manager.graph.providers('lib')
    declarations = list(manager.iter_dependencies(['Root', 'Lib'], recursive=True))
    assert [(d.mod.filename, d.dep.name) for d in declarations] == [
        ('Root.zip', 'Lib'),
        ('Bundle.zip', 'Nested'),
        ('Bundle.zip', 'Nested'),
        ('New.zip', 'Next'),
        ('Root.zip', 'Absent'),
        ('Root.zip', 'API'),
    ]
    assert declarations[0].dep is root.primary_metadata.dependencies[0]
    assert declarations[1].mod is bundle and declarations[1].metadata is bundle.manifest[0]
    assert declarations[1] is not declarations[2]
    assert [d.dep.name for d in manager.iter_dependencies('file:Bundle.zip')] == [
        'Nested',
        'Nested',
        'Unrelated',
    ]
    assert list(manager.iter_dependencies('name:Lib')) == declarations[1:4]
    assert list(manager.iter_dependencies('Root', include_optional=True))[-1].optional
    assert list(manager.iter_dependents('Absent')) == [declarations[4]]
    assert next(manager.iter_dependents('absent'), None) is None
    assert list(manager.iter_dependents('Nested', recursive=True)) == [
        declarations[1],
        declarations[0],
        declarations[2],
    ]
    with pytest.raises(ValueError, match='does not belong'):
        tuple(manager.graph.iter_dependencies(bundle.model_copy()))


def test_graph_consumes_iterators_in_order_and_reuses_existing_declarations() -> None:
    mods = [_mod('Map', 'Helper'), _mod('Helper')]
    graph = DepGraph(iter(mods))
    declaration = next(graph.iter_dependencies(mods[0]))
    assert DepGraph(graph) is graph
    manager = ModManager(graph, disabled='Helper.zip')
    assert manager.graph is graph
    assert next(manager.iter_dependents('Helper')) is declaration
    assert manager.selection.enabled == ('Map.zip',)

    other = ModManager(reversed(mods))
    assert other.selection.enabled == ('Helper.zip', 'Map.zip')
    assert next(other.iter_dependencies('Map')).mod is mods[0]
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
    manager = ModManager([_mod('Map', 'Helper', 'Other'), _mod('Helper')])
    forward = manager.iter_dependencies('Map')
    helper = next(forward)
    assert next(manager.iter_dependents('Helper')) is helper
    assert next(manager.iter_dependencies('Map')) is helper
    assert [item.dep.name for item in forward] == ['Other']


def test_declaration_cycles_expand_each_occurrence_once_even_with_multiple_roots() -> None:
    mods = [_mod('A', 'B', optional=('C',)), _mod('B', 'A'), _mod('C', 'A')]
    manager = ModManager(mods, disabled=['C.zip'])
    forward = manager.iter_dependencies('A', recursive=True)
    assert [d.dep.name for d in forward] == ['B', 'A']
    all_edges = list(manager.iter_dependencies(['A', 'B'], recursive=True, include_optional=True))
    assert [d.dep.name for d in all_edges] == ['B', 'A', 'C', 'A']
    assert next(manager.iter_dependents('C'), None) is None
    reverse = list(manager.iter_dependents(['C', 'A'], recursive=True, include_optional=True))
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
    from berries.game.mods import management

    manager = ModManager(
        [_mod('A', 'Helper'), _mod('Helper'), _mod('Off', 'Helper')], disabled=['Off.zip']
    )
    monkeypatch.delattr(management, 'resolve_mod_loading')
    monkeypatch.delattr(management, 'select_packages')
    assert next(manager.iter_dependencies('A')).dep.name == 'Helper'
    assert len(list(manager.iter_dependents('Helper'))) == 2
    assert manager.disable_impact('A') == DepImpact((), ('Helper.zip',))
    assert manager.removal_impact('A') == DepImpact((), ())
    assert manager.removal_impact('Helper').affected == ('A.zip', 'Off.zip')


def test_operation_results_separate_selection_switches_and_removal() -> None:
    root, helper = _mod('Root', 'Helper'), _mod('Helper')
    manager = ModManager([root, helper, _mod('Unused')], disabled=['Unused.zip'])
    check = manager.check()
    assert isinstance(check, ModCheck)
    assert check.selection == ModSelection(('Root.zip', 'Helper.zip'), ('Unused.zip',))
    assert check.loading.mods == (helper, root)
    assert not hasattr(check, 'changes')
    plan = manager.enable('Unused')
    assert isinstance(plan, ModEnablePlan) and not hasattr(plan, 'impact')
    assert plan.changes == ModChanges(('Unused.zip',), ())
    assert manager.enable('Unused', recursive=True) == plan
    assert manager.resolve('Unused').changes.to_disable == ('Root.zip', 'Helper.zip')
    switch = manager.disable(iter(['Helper']), dependents=True)
    assert isinstance(switch, ModDisablePlan)
    assert switch.impact == manager.disable_impact(['Helper'], dependents=True)
    assert switch.changes == ModChanges((), ('Root.zip', 'Helper.zip'))
    removal = manager.remove('Helper')
    assert isinstance(removal, ModRemoval)
    assert removal.impact == manager.removal_impact('Helper')
    assert removal.selection.changes_from(check.selection) == ModChanges((), ())
    assert removal.issues[0].kind == 'missing'
    assert manager.selection == check.selection
    assert manager.check() == check


def test_selection_membership_and_changes_preserve_discovery_order_across_inventories() -> None:
    original = ModSelection(('Y', 'Removed', 'B'), ('Z', 'A'))
    current = ModSelection(('Z', 'Added', 'A'), ('Y', 'B'))
    assert original.enabled_set == {'Y', 'Removed', 'B'}
    assert original.disabled_set == {'Z', 'A'}
    assert current.changes_from(original) == ModChanges(('Z', 'A'), ('Y', 'B'))
    assert original.changes_from(current) == ModChanges(('Y', 'B'), ('Z', 'A'))


def test_selection_is_a_read_only_baseline_shared_with_the_checked_plan() -> None:
    manager = ModManager([_mod('A'), _mod('B', 'A')], disabled=['B.zip'])
    plan = manager.enable('B')
    with pytest.raises(AttributeError):
        manager.selection = plan.selection  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(AttributeError):
        manager.graph = DepGraph([])  # pyright: ignore[reportAttributeAccessIssue]
    both = manager.with_selection(plan.selection)
    assert both.graph is manager.graph
    assert both.check() == plan.check
    assert both.enable('A').changes == ModChanges((), ())
    assert both.disable('A').impact.affected == ('B.zip',)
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
    assert [(r.name, r.source and r.source.name, r.dependency) for r in conflict.requirements] == [
        ('X', None, None),
        ('Y', None, None),
        ('Lib', 'X', _dep('Lib@1.0')),
        ('Lib', 'Y', _dep('Lib@2.0')),
    ]
    (pair,) = conflict.duplicates
    assert {pair.left, pair.right} == set(manager.graph.providers('Lib'))
    (conflict,) = manager.resolve(['One.zip', 'Two.zip']).resolution_issues
    assert isinstance(conflict, ResolutionConflict)
    assert {r.filename for r in conflict.requirements} == {'One.zip', 'Two.zip'}
    (conflict,) = manager.enable('Y', recursive=True).resolution_issues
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
    plan = manager.enable('App', recursive=True)
    assert not plan.resolution_issues
    assert plan.changes.to_enable == ('App.zip',)
    assert manager.enable(['App', 'O'], recursive=True).changes.to_enable == ('App.zip', 'H.zip')
    manager = ModManager(
        [
            _mod('App', optional=('O@2.0',), file='Bad.zip', version='1.1'),
            _mod('App', optional=('O',), file='Good.zip'),
            _mod('O'),
        ],
        disabled=['Bad.zip', 'Good.zip'],
    )
    assert manager.enable('App', recursive=True).changes.to_enable == ('Good.zip',)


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
        plan = manager.resolve(['Map', target])
        assert not plan.resolution_issues and not plan.issues
        assert alternative in plan.selection.enabled
    assert not manager.resolve('Map').issues


@pytest.mark.parametrize('collision', ['A', 'Everest', 'Celeste'])
def test_resolver_avoids_impossible_sibling_names(collision: str) -> None:
    bad = ScannedMod(
        mod=LocalMod('Bad.zip'),
        is_archive=True,
        manifest=(
            ModMetadata(name='A', version=Version.parse('1.1')),
            ModMetadata(name=collision),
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
        (i.name, i.dependency.name, i.kind)
        for i in manager.check().issues
        if isinstance(i, DepIssue)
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


def test_provider_hash_uses_position_but_equality_includes_metadata() -> None:
    first = Provider('Pack.zip', ModMetadata(name='First'), 0)
    changed = Provider('Pack.zip', ModMetadata(name='Changed'), 0)
    assert hash(first) == hash(changed)
    assert first != changed and len({first, changed}) == 2


def test_identical_manifest_entries_keep_distinct_registration_identities() -> None:
    item = ModMetadata(name='A')
    mod = ScannedMod(mod=LocalMod('A.zip'), is_archive=True, manifest=(item, item))
    check = ModManager([mod]).check()
    (issue,) = check.issues
    assert isinstance(issue, DuplicateName)
    assert issue.selected == issue.providers[0] == check.loading.providers['A']
    assert issue.source == issue.providers[1] == check.loading.duplicates[0]
    assert issue.source != issue.selected and issue.source.index == 1
    assert not hasattr(issue, 'dependency')


def test_many_overlapping_roots_emit_each_declaration_once_from_the_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mods = [_mod(f'P{i}', f'P{i + 1}') for i in range(300)]
    manager = ModManager(mods)
    graph = manager.graph
    visits: list[DepDeclaration] = []

    def counted[**P](
        query: Callable[P, Iterator[DepDeclaration]],
    ) -> Callable[P, Iterator[DepDeclaration]]:
        def collect(*args: P.args, **kwargs: P.kwargs) -> Iterator[DepDeclaration]:
            for declaration in query(*args, **kwargs):
                visits.append(declaration)
                yield declaration

        return collect

    monkeypatch.setattr(graph, 'iter_dependencies', counted(graph.iter_dependencies))
    monkeypatch.setattr(graph, 'iter_dependents', counted(graph.iter_dependents))
    declarations = manager.iter_dependencies((f'P{i}' for i in range(300)), recursive=True)
    assert not visits
    first = next(declarations)
    assert visits == [first]
    forward = [first, *declarations]
    assert len(forward) == 300 and visits == forward
    visits.clear()
    reverse = manager.iter_dependents((f'P{i}' for i in range(300, 0, -1)), recursive=True)
    assert not visits
    assert next(reverse) is forward[-1]
    assert visits == [forward[-1]]
    assert list(reverse) == forward[-2::-1]
    assert visits == forward[::-1]
    assert list(graph.iter_dependencies([mods[0], 'P0', mods[1]])) == forward[:2]


def test_switch_eligibility_distinguishes_load_issues_from_unsolved_requirements() -> None:
    manager = ModManager([_mod('Root', 'Missing')], disabled=['Root.zip'])
    direct = manager.enable('Root')
    assert not direct.can_apply() and direct.can_apply(allow_issues=True)
    assert manager.disable('Root').can_apply()
    for plan in (manager.resolve('Root'), manager.enable('Root', recursive=True)):
        assert not plan.can_apply() and not plan.can_apply(allow_issues=True)
