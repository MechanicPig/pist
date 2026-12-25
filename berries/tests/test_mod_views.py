"""Inventory, declaration and registered views of the same local installation."""

import pytest

from berries.game.mods import ModManager
from berries.game.mods.dependencies import (
    BlockedDep,
    BuiltinVersions,
    CyclicDep,
    DepChain,
    DisabledDep,
    IncompatibleDep,
    MissingDep,
)
from berries.game.mods.inventory import ModInventory
from berries.game.version import Version
from test_support.mod_factory import make_metadata, make_mod_info


def test_inspect_reuses_the_checked_inventory_and_loading(monkeypatch: pytest.MonkeyPatch) -> None:
    from berries.game.mods.management import manager as manager_module

    root = make_mod_info('Map', make_metadata('Map', 'Helper', 'Everest@1.4'))
    helper = make_mod_info('Helper', make_metadata('Helper'))
    versions = BuiltinVersions(mod_loader=Version('1.5'))
    manager = ModManager([root], builtin_versions=versions)
    addition = manager.add(helper)
    both = ModManager([root, helper], builtin_versions=versions)
    removal = both.remove('Helper')
    results = [both.check(), both.disable('Helper'), both.enable('Map'), both.resolve('Map')]
    monkeypatch.delattr(manager_module, 'resolve_mod_loading')
    for result in [*results, addition, removal]:
        view = result.inspect()
        assert view.check is result
        assert view.graph is result.graph
        assert set(view.graph.mods) == result.selection.enabled_set | result.selection.disabled_set
        assert (
            view.dependencies(next(root.iter_providers()))[1].current_version == versions.mod_loader
        )
    added = addition.inspect()
    assert added.graph.mods['Helper'] is helper and not added.gaps()
    assert added.dependencies(next(root.iter_providers()))[0].state == 'satisfied'
    removed = removal.inspect()
    assert not removed.providers('Helper')
    assert removed.gaps()['Helper'][0].state == 'missing'


def test_inventory_queries_return_independent_lists() -> None:
    bundle = make_mod_info('Pack', make_metadata('B'), make_metadata('A'), make_metadata('B'))
    other = make_mod_info('Other', make_metadata('C'))
    inventory = ModInventory((bundle, other), ('Other',))
    inventory.enabled_mods.clear()
    bundle.module_names.sort()
    assert inventory.enabled_mods == [bundle]
    assert bundle.primary is bundle.manifest[0]
    assert bundle.module_names == ['B', 'A', 'B']


def test_view_queries_can_be_edited_without_changing_the_indexes() -> None:
    view = ModManager(
        [
            make_mod_info('Root', make_metadata('Root', 'Helper')),
            make_mod_info('Helper', make_metadata('Helper', 'Missing')),
        ]
    ).inspect()
    (root,) = view.providers('Root')
    (helper,) = view.providers('Helper')
    missing = view.missing
    gaps = view.gaps()
    gaps.pop('Missing').clear()
    assert view.gaps() == {'Missing': list(view.dependencies(helper))}
    assert missing['Missing'] == view.dependencies(helper)

    orphans = view.orphans('Root')
    orphans.pop('Helper').clear()
    assert view.orphans('Root') == {'Helper': list(view.dependencies(root))}
    view.issues_for(root).clear()
    view.issues_for(root, recursive=True).clear()
    assert [issue.kind for issue in view.issues_for(root)] == ['blocked']
    assert [issue.kind for issue in view.issues_for(root, recursive=True)] == ['blocked', 'missing']


def test_view_keeps_candidates_and_manifest_entries_distinct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from berries.game.mods.management import manager as manager_module

    bundle = make_mod_info(
        'Pack.zip',
        make_metadata('A', 'H'),
        make_metadata('B', 'Missing'),
        make_metadata('A', 'Other'),
    )
    manager = ModManager(
        [
            bundle,
            make_mod_info('H.zip', make_metadata('H')),
            make_mod_info('Old.zip', make_metadata('A', 'Absent')),
        ],
        disabled='Old.zip',
    )
    view = manager.inspect()
    early = ModManager([manager.mods['H.zip'], bundle]).inspect()
    monkeypatch.delattr(manager_module, 'resolve_mod_loading')
    first, second, third = view.providers('A')
    assert manager.graph.duplicates == view.duplicates == {'A': (first, second, third)}
    assert [r.name for r in view.modules] == ['A', 'B', 'A', 'H', 'A']
    assert view[first].loaded and view[second].enabled and not view[second].loaded
    assert not view[third].enabled
    assert [view.dependencies(p)[0].name for p in view.providers('A')] == ['H', 'Other', 'Absent']
    assert [d.provider for d in manager.graph.iter_dependencies('A')] == [first, second, third]
    assert set(view.missing) == {'Missing', 'Other', 'Absent'}
    # When the first A is still waiting for H, the other A joins the delayed queue.
    assert [i.kind for i in view[second].issues] == ['missing']
    assert [i.kind for i in early[second].issues] == ['duplicate']
    assert view.issues == view.check.issues
    assert [p.name for p in view.roots(scope='loaded')] == ['A']


def test_inventory_gaps_preserve_versions_and_exclude_optional_and_engine() -> None:
    m = ModManager(
        [
            make_mod_info(
                'A', make_metadata('A', 'API@1.6', 'X', 'Y@2.0', 'Z', optional=('Maybe',))
            ),
            make_mod_info('B', make_metadata('B', 'X@1.4', 'EverestCore')),
            make_mod_info('Y', make_metadata('Y')),
            make_mod_info('Z', make_metadata('Z')),
        ],
        disabled=('B', 'Z'),
        builtin_versions=BuiltinVersions(mod_loader=Version('1.5')),
    )
    v = m.inspect()
    assert list(v.missing) == ['X']
    assert [(r.source.name, r.spec.version) for r in v.missing['X']] == [
        ('A', None),
        ('B', Version('1.4')),
    ]
    assert list(v.gaps()) == ['X', 'Y']
    assert list(v.gaps(include_optional=True)) == ['X', 'Y', 'Maybe']
    assert len(v.gaps(scope='enabled')['X']) == 1
    a = v.providers('A')[0]
    core, x, y, z, maybe = v.dependencies(a)
    assert core.name == 'Everest' and core.spec.name == 'API'
    assert core.current_version == Version('1.5') and core.state == 'version'
    assert y.current_version == Version('1.0') and not y.compatible
    assert z.compatible == z.providers and z.state == 'disabled'
    assert x.state == 'missing' and maybe.optional and maybe.state == 'missing'
    assert not v.gaps(scope='loaded')


def test_view_groups_equal_requirements_once_per_provider() -> None:
    view = ModManager(
        [
            make_mod_info('A', make_metadata('A', 'H', 'H', 'X@1.2-dev', 'X@1.2', 'X@2.0')),
            make_mod_info('H', make_metadata('H')),
        ]
    ).inspect()
    a, helper = (row.provider for row in view.modules)
    installed, first, second = view.dependencies(a)
    assert view.dependents(helper) == [installed]
    assert view.gaps() == {'X': [first, second]}
    assert first.spec is a.metadata.dependencies[2]
    assert second.spec is a.metadata.dependencies[4]


def test_view_reverse_scope_tracks_actual_binding_and_subsequent_health_causes() -> None:
    m = ModManager(
        [
            make_mod_info('A', make_metadata('A', 'H', 'B', optional=('H',))),
            make_mod_info('B', make_metadata('B', 'Missing')),
            make_mod_info('H1', make_metadata('H')),
            make_mod_info('H2', make_metadata('H')),
            make_mod_info('C', make_metadata('C', 'H')),
            make_mod_info('Off', make_metadata('Off', 'H')),
        ],
        disabled=('H2', 'Off'),
    )
    v = m.inspect()
    old, new = v.providers('H')
    assert len(v.dependents(old)) == 3
    assert len(v.dependents(new, scope='enabled', include_optional=True)) == 3
    assert [d.source.name for d in v.dependents(old, scope='loaded')] == ['C']
    assert not v.dependents(new, scope='loaded')
    a = v.providers('A')[0]
    assert [d.state for d in v.dependencies(a)] == ['satisfied', 'blocked', 'satisfied']
    assert [i.kind for i in v.issues_for(a, recursive=True)] == ['blocked', 'missing']
    assert [i.kind for i in v.issues_for(a)] == ['blocked']


def test_trace_follows_one_requirement_and_only_its_enabled_compatible_providers() -> None:
    view = ModManager(
        [
            make_mod_info('Root', make_metadata('Root', 'A@1.1', 'Unrelated')),
            make_mod_info('Old', make_metadata('A', 'OldGap')),
            make_mod_info('Off', make_metadata('A', 'OffGap', version='1.1')),
            make_mod_info(
                'Bundle',
                make_metadata('A', 'Missing', 'Disabled', version='1.1'),
                make_metadata('A', optional=('H@2.0',), version='1.2'),
            ),
            make_mod_info('H', make_metadata('H')),
            make_mod_info('Disabled', make_metadata('Disabled')),
        ],
        disabled=('Off', 'Disabled'),
    ).inspect()
    (root,) = view.providers('Root')
    _, _, first, second = view.providers('A')
    issue, unrelated = view[root].issues
    assert isinstance(issue, BlockedDep)
    assert issue.blockers == (first, second)
    missing, disabled, incompatible = view.iter_root_causes(issue)
    assert isinstance(missing, MissingDep) and missing.spec.name == 'Missing'
    assert isinstance(disabled, DisabledDep)
    assert isinstance(incompatible, IncompatibleDep) and incompatible.optional
    assert list(view.iter_dep_chains(issue)) == [
        DepChain((root, first), missing),
        DepChain((root, first), disabled),
        DepChain((root, second), incompatible),
    ]
    assert isinstance(unrelated, MissingDep)
    assert list(view.iter_root_causes(unrelated)) == [unrelated]
    assert list(view.iter_dep_chains(unrelated)) == [DepChain((root,), unrelated)]


def test_shared_causes_keep_both_paths_and_distinct_declarations() -> None:
    view = ModManager(
        [
            make_mod_info('Root', make_metadata('Root', 'A')),
            make_mod_info('A', make_metadata('A', 'B', 'C')),
            make_mod_info('B', make_metadata('B', 'D')),
            make_mod_info('C', make_metadata('C', 'D')),
            make_mod_info('D', make_metadata('D', 'Missing', 'Missing')),
        ]
    ).inspect()
    root, a, b, c, d = (row.provider for row in view.modules)
    (issue,) = view[root].issues
    assert isinstance(issue, BlockedDep)
    causes = list(view.iter_root_causes(issue))
    assert causes == list(view[d].issues)
    assert len(causes) == 2
    assert causes[0] is not causes[1]
    assert list(view.iter_dep_chains(issue)) == [
        DepChain((root, a, branch, d), cause) for branch in (b, c) for cause in causes
    ]


def test_trace_stops_at_the_first_cyclic_declaration() -> None:
    view = ModManager(
        [
            make_mod_info('Root', make_metadata('Root', 'A')),
            make_mod_info('A', make_metadata('A', 'B')),
            make_mod_info('B', make_metadata('B', 'A', 'Missing')),
        ]
    ).inspect()
    root, a, _ = (row.provider for row in view.modules)
    (issue,) = view[root].issues
    (cycle,) = view[a].issues
    assert isinstance(issue, BlockedDep)
    assert isinstance(cycle, CyclicDep)
    assert list(view.iter_root_causes(issue)) == [cycle]
    assert list(view.iter_dep_chains(issue)) == [DepChain((root, a), cycle)]
    assert view.issues_for(root, recursive=True) == list(view.issues)


def test_roots_ignore_optional_and_out_of_scope_consumers() -> None:
    view = ModManager(
        [
            make_mod_info('A', make_metadata('A', optional=('H',))),
            make_mod_info('H', make_metadata('H')),
            make_mod_info('Off', make_metadata('Off', 'H')),
        ],
        disabled='Off',
    ).inspect()
    assert [p.name for p in view.roots()] == ['A', 'Off']
    assert [p.name for p in view.roots(scope='enabled')] == ['A', 'H']
    assert [p.name for p in view.roots(scope='loaded')] == ['A', 'H']


def test_orphan_reasons_reuse_the_planned_consumers(monkeypatch: pytest.MonkeyPatch) -> None:
    from berries.game.mods import dependencies

    manager = ModManager(
        [
            make_mod_info('A', make_metadata('A', 'H', 'L'), make_metadata('Other', 'L')),
            make_mod_info('H', make_metadata('H')),
            make_mod_info('L', make_metadata('L')),
            make_mod_info('Off', make_metadata('Off', 'L')),
        ],
        disabled='Off',
    )
    view = manager.inspect()
    assert not view.orphans('H', enable_only=True)
    plan = manager.disable('H', dependents=True, recursive=True)
    removal = manager.remove(['A', 'Off'])
    monkeypatch.delattr(dependencies, 'removal_impact')
    assert plan.impact.affected == ('A',)
    assert plan.impact.orphaned == ('L',)
    assert plan.impact.orphan_consumers == {'L': ('A',)}
    assert [d.source.name for d in view.orphan_reasons(plan.impact)['L']] == ['A', 'Other']
    assert removal.impact.orphan_consumers == {'H': ('A',), 'L': ('A', 'Off')}
    assert [d.source.name for d in view.orphan_reasons(removal.impact)['L']] == [
        'A',
        'Other',
        'Off',
    ]
    with pytest.raises(ValueError, match='before removal'):
        removal.inspect().orphan_reasons(removal.impact)


def test_orphans_have_explicit_removal_context_and_reasons() -> None:
    m = ModManager(
        [
            make_mod_info('A', make_metadata('A', 'H', 'Shared')),
            make_mod_info('B', make_metadata('B', 'Shared')),
            make_mod_info('H', make_metadata('H', 'Nested')),
            make_mod_info('Nested', make_metadata('Nested')),
            make_mod_info('Shared', make_metadata('Shared')),
        ],
        disabled='B',
    )
    v = m.inspect()
    reasons = v.orphans('A')
    assert reasons == v.orphans('A', enable_only=False)
    assert list(reasons) == ['H', 'Nested']
    assert [d.source.name for d in reasons['Nested']] == ['H']
    enabled = v.orphans('A', enable_only=True)
    assert tuple(enabled) == m.disable_impact('A').orphaned == ('H', 'Nested', 'Shared')
    assert [d.source.name for d in enabled['Shared']] == ['A']
    assert not v.orphans('B', enable_only=True)
    with pytest.raises(ValueError, match='Unknown'):
        v.orphans('nope')
