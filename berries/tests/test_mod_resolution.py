"""Public constraint and policy interfaces. Each request is an independent preview."""

from itertools import product
from pathlib import PurePosixPath

import pytest
from pysat.solvers import Solver

from berries.game.mods import ModManager
from berries.game.mods.dependencies import BuiltinVersions, ModConflictRule, resolve_mod_loading
from berries.game.mods.manifest import ModuleSpec
from berries.game.mods.resolution import (
    ModRequirement,
    ResolutionConflict,
    ResolutionCycle,
    ResolutionLimit,
)
from berries.game.mods.resolution.constraints import ResolutionRules
from berries.game.version import Version
from test_support.mod_factory import make_metadata, make_mod_info


def test_choose_only_required_files_including_versioned_profile_roots() -> None:
    manager = ModManager(
        [
            make_mod_info('Map', make_metadata('A', 'B', optional=('Extra',))),
            make_mod_info('Low', make_metadata('B', 'Unused')),
            make_mod_info('High', make_metadata('B', 'Left', 'Right', version='1.1')),
            make_mod_info('Left', make_metadata('Left')),
            make_mod_info('Right', make_metadata('Right')),
            make_mod_info('Unused', make_metadata('Unused')),
            make_mod_info('Extra', make_metadata('Extra')),
        ]
    )
    plan = manager.resolve('A')
    assert plan.can_apply() and plan.selection.enabled == ('Map', 'High', 'Left', 'Right')
    assert manager.resolve('A', keep_disabled='Right').selection.enabled == ('Map', 'Low', 'Unused')
    assert manager.resolve('A', keep_enabled=['Low', 'Extra']).selection.enabled == (
        'Map',
        'Low',
        'Unused',
        'Extra',
    )
    assert manager.resolve('A', include_optional=True).selection.enabled == (
        'Map',
        'High',
        'Left',
        'Right',
        'Extra',
    )
    files = (provider.filename for provider in manager.graph.providers('B'))
    assert not manager.resolve('A', keep_disabled=files).can_apply(allow_issues=True)
    dep = ModuleSpec(name='B', version=Version('1.1'))
    assert manager.resolve(dep).selection.enabled == ('High', 'Left', 'Right')
    assert not manager.resolve(dep, keep_disabled='High').can_apply()
    unknown = manager.resolve(ModuleSpec(name='Uninstalled'))
    assert not unknown.can_apply() and not unknown.selection.enabled
    (failure,) = unknown.resolution_issues
    assert failure == ResolutionConflict(
        requirements=(ModRequirement('Uninstalled', ModuleSpec(name='Uninstalled')),)
    )
    assert not manager.graph.providers('Uninstalled')


@pytest.mark.parametrize(
    ('excluded', 'selected', 'expected_calls'),
    [((), 'High', 2), (('High',), 'Low', 3)],
)
def test_shared_dependency_reuses_one_sat_choice(
    monkeypatch: pytest.MonkeyPatch,
    excluded: tuple[str, ...],
    selected: str,
    expected_calls: int,
) -> None:
    solve = Solver.solve
    calls = 0

    def checked_solve(solver: Solver, *, assumptions: list[int]) -> bool | None:
        nonlocal calls
        calls += 1
        assert len(assumptions) == len(set(assumptions))
        return solve(solver, assumptions=assumptions)

    monkeypatch.setattr(Solver, 'solve', checked_solve)
    targets = [f'Root{i}' for i in range(100)]
    mods = [make_mod_info(name, make_metadata(name, 'Lib')) for name in targets]
    mods.append(make_mod_info('Low', make_metadata('Lib')))
    mods.append(make_mod_info('High', make_metadata('Lib', version='1.2')))
    plan = ModManager(mods).resolve(targets, keep_disabled=excluded)
    assert plan.can_apply() and plan.selection.enabled_set == set(targets) | {selected}
    assert calls == expected_calls


def test_module_targets_choose_a_joint_solution_but_cannot_replace_pinned_files() -> None:
    manager = ModManager(
        [
            make_mod_info('A2.zip', make_metadata('A', 'Lib@2.0', version='1.2')),
            make_mod_info('A1.zip', make_metadata('A', 'Lib@1.0')),
            make_mod_info('B2.zip', make_metadata('B', 'Lib@3.0', version='1.2')),
            make_mod_info('B1.zip', make_metadata('B', 'Lib@1.0')),
            make_mod_info('Lib1', make_metadata('Lib')),
            make_mod_info('Lib2', make_metadata('Lib', version='2.0')),
            make_mod_info('Lib3', make_metadata('Lib', version='3.0')),
        ]
    )
    assert manager.resolve('A').selection.enabled == ('A2.zip', 'Lib2')
    assert manager.resolve('B').selection.enabled == ('B2.zip', 'Lib3')
    plan = manager.resolve(['A', 'B'])
    assert plan.can_apply() and plan.selection.enabled == ('A1.zip', 'B1.zip', 'Lib1')
    assert not manager.resolve('B', keep_enabled='A2.zip').can_apply()
    assert not manager.resolve(['A', 'B'], keep_disabled='B1.zip').can_apply()


def test_conflict_rule_members_are_an_unordered_set() -> None:
    helper = ModuleSpec(name='Helper', version=Version('1.2-beta'))
    same = ModuleSpec(name='Helper', version=Version(1, 2))
    rule = ModConflictRule('Root', helper, 'Other', same, 'Root')
    reordered = ModConflictRule('Other', same, 'Root')

    assert isinstance(rule.members, frozenset)
    assert rule.members == {'Root', helper, 'Other'}
    assert rule == reordered
    assert len({rule, reordered}) == 1
    assert rule != ModConflictRule('Root', 'Helper', 'Other')
    assert rule != ModConflictRule('Root', helper, 'Other.zip')


def test_conflict_needs_two_distinct_members() -> None:
    with pytest.raises(ValueError):
        ModConflictRule('Single')
    with pytest.raises(ValueError):
        ModConflictRule('A', 'A')


def test_conflicts_reject_file_selectors_and_match_literal_module_names() -> None:
    with pytest.raises(TypeError, match='ModuleSpec'):
        ModConflictRule('Root', PurePosixPath('A.zip'))  # pyright: ignore[reportArgumentType]
    graph = ModManager(
        [
            make_mod_info('A.zip', make_metadata('A')),
            make_mod_info('B.zip', make_metadata('file:A.zip'), make_metadata('name:A')),
            make_mod_info('C.zip', make_metadata('A.zip')),
        ]
    ).graph
    rule = ModConflictRule('file:A.zip', 'A.zip')
    assert not rule.matches(graph, {'A.zip', 'B.zip'})
    assert rule.matches(graph, {'B.zip', 'C.zip'})
    assert ModConflictRule('file:A.zip', 'name:A').matches(graph, {'B.zip'})
    assert not ModConflictRule('A', 'a.zip').matches(graph, graph.mods.keys())


def test_conflict_encoding_is_independent_of_member_iteration_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = ModManager(
        [
            make_mod_info('A2', make_metadata('A', version='1.2')),
            make_mod_info('A1', make_metadata('A')),
            make_mod_info('B', make_metadata('B')),
            make_mod_info('C', make_metadata('C')),
        ]
    )
    rules = ResolutionRules(manager.graph, manager.builtin_versions)
    rule = ModConflictRule('A', 'B', 'C')
    groups = list(rule.iter_groups(manager.graph))
    monkeypatch.setattr(rule, 'iter_groups', lambda graph: iter(groups))
    before = list(rules.iter_constraints([], set(), (), [rule], False))
    groups.reverse()
    assert list(rules.iter_constraints([], set(), (), [rule], False)) == before


def test_soft_conflict_matching_is_independent_of_enforcement() -> None:
    m = ModManager(
        [
            make_mod_info('A.zip', make_metadata('A')),
            make_mod_info('B-v1', make_metadata('B')),
            make_mod_info('B-v2', make_metadata('B', version='1.2')),
            make_mod_info('C.zip', make_metadata('C')),
        ],
        disabled='B-v1',
    )
    new = ModuleSpec(name='B', version=Version('1.2'))
    rule = ModConflictRule('A', new, 'C')
    absent = ModConflictRule('A', 'Unknown')
    assert sorted(rule.iter_groups(m.graph)) == [['A.zip'], ['B-v2'], ['C.zip']]
    assert sorted(absent.iter_groups(m.graph)) == [[], ['A.zip']]
    view = m.inspect()
    (matched,) = view.conflicts([rule, absent])
    assert matched is rule and not view.issues
    assert m.resolve(['A', 'B', 'C']).can_apply()
    p = m.resolve(['A', 'B', 'C'], conflicts=[rule])
    assert p.can_apply() and p.selection.enabled == ('A.zip', 'B-v1', 'C.zip')
    assert not m.with_selection(p.selection).inspect().conflicts([rule])
    assert m.resolve(['A', 'B'], conflicts=[rule]).selection.enabled == ('A.zip', 'B-v2')
    blocked = m.resolve(['A', new, 'C'], conflicts=[rule])
    assert not blocked.can_apply(allow_issues=True)
    (issue,) = blocked.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    (reported,) = issue.rules
    assert reported is rule
    assert [r.name for r in issue.requirements] == ['A', 'B', 'C']
    assert m.selection.enabled == ('A.zip', 'B-v2', 'C.zip')


def test_conflicts_account_for_whole_mod_and_multiple_providers() -> None:
    m = ModManager(
        [
            make_mod_info('Together', make_metadata('A'), make_metadata('X')),
            make_mod_info('B1', make_metadata('B')),
            make_mod_info('B2', make_metadata('B')),
        ]
    )
    pair = ModConflictRule('X', 'B')
    assert not m.resolve(['A', 'B'], conflicts=[pair]).can_apply()
    assert not m.resolve('A', conflicts=[ModConflictRule('A', 'X')]).can_apply()
    with pytest.raises(ValueError, match='Unknown Mod filename'):
        m.resolve(keep_disabled='X')
    assert not m.resolve(keep_enabled='Together', keep_disabled='Together').can_apply()
    assert m.resolve(conflicts=[pair]).can_apply()


def test_automatic_disable_is_an_explicit_choice_and_cannot_override_retained_consumers() -> None:
    m = ModManager(
        [
            make_mod_info('A', make_metadata('A')),
            make_mod_info('B', make_metadata('B')),
            make_mod_info('C', make_metadata('C', 'B')),
        ],
        disabled='A',
    )
    rule = ModConflictRule('A', 'B')
    warning = m.enable('A', recursive=True)
    assert warning.can_apply() and not warning.changes.to_disable
    assert m.with_selection(warning.selection).inspect().conflicts([rule]) == [rule]
    blocked = m.resolve('A', keep_enabled='C', keep_disabled='B', conflicts=[rule])
    assert not blocked.can_apply()
    off = m.disable('B', dependents=True)
    change = m.resolve(
        'A',
        keep_enabled=off.selection.enabled,
        keep_disabled='B',
        conflicts=[rule],
    )
    assert change.can_apply()
    assert change.changes.to_disable == ('B', 'C') and change.changes.to_enable == ('A',)


def test_optional_expansion_leaves_missing_optional_uninstalled() -> None:
    m = ModManager(
        [
            make_mod_info('A', make_metadata('A', optional=('B', 'Missing'))),
            make_mod_info('B', make_metadata('B', 'C')),
            make_mod_info('C', make_metadata('C')),
        ],
        disabled=['A', 'B', 'C'],
    )
    plan = m.enable('A', recursive=True, include_optional=True)
    assert plan.can_apply() and plan.selection.enabled == ('A', 'B', 'C')
    assert m.resolve('A').selection.enabled == ('A',)
    with pytest.raises(ValueError, match='recursive'):
        m.enable('A', include_optional=True)


def test_missing_branches_and_an_independent_conflict_are_all_diagnosed() -> None:
    m = ModManager(
        [
            make_mod_info('A', make_metadata('A', 'B', 'X')),
            make_mod_info('B', make_metadata('B', 'Y', 'Z@2.0')),
            make_mod_info('Z', make_metadata('Z')),
            make_mod_info('Other', make_metadata('Other', 'X@1.1')),
        ]
    )
    rule = ModConflictRule('A', 'Other')
    plan = m.resolve(['A', 'Other'], conflicts=[rule])
    assert not plan.can_apply(allow_issues=True)
    conflicts = [i for i in plan.resolution_issues if isinstance(i, ResolutionConflict)]
    assert len(conflicts) == len(plan.resolution_issues)
    assert [r for c in conflicts for r in c.rules] == [rule]
    assert {(r.source.name, r.name) for c in conflicts for r in c.requirements if r.source} == {
        ('A', 'B'),
        ('A', 'X'),
        ('B', 'Y'),
        ('B', 'Z'),
        ('Other', 'X'),
    }
    assert [(i.name, i.kind) for i in plan.issues] == [
        ('A', 'blocked'),
        ('A', 'missing'),
        ('B', 'missing'),
        ('B', 'version'),
        ('Other', 'missing'),
    ]


def test_exclusion_reports_required_secondary_module() -> None:
    manager = ModManager(
        [
            make_mod_info('Map', make_metadata('Root', 'Helper')),
            make_mod_info('Pack', make_metadata('Other'), make_metadata('Helper')),
        ]
    )
    (issue,) = manager.resolve('Root', keep_disabled='Pack').resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert any(r.excluded and r.filename == 'Pack' for r in issue.requirements)
    assert any(
        r.source and r.source.name == 'Root' and r.name == 'Helper' for r in issue.requirements
    )


def test_exclusion_tracks_each_explicitly_disabled_candidate() -> None:
    manager = ModManager(
        [
            make_mod_info('Map', make_metadata('Root', 'Helper')),
            make_mod_info('One', make_metadata('A'), make_metadata('Helper')),
            make_mod_info('Two', make_metadata('B'), make_metadata('Helper')),
        ]
    )
    (issue,) = manager.resolve('Root', keep_disabled=['One', 'Two']).resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert any(r.name == 'Helper' and r.source is not None for r in issue.requirements)
    assert {r.filename for r in issue.requirements if r.excluded} == {'One', 'Two'}


def test_file_pins_and_exclusions_ignore_unrelated_namesakes() -> None:
    manager = ModManager(
        [
            make_mod_info('Pack', make_metadata('Other'), make_metadata('Helper')),
            make_mod_info('Elsewhere', make_metadata('Pack')),
        ]
    )
    assert manager.resolve(keep_enabled='Pack').selection.enabled == ('Pack',)
    plan = manager.resolve(keep_enabled='Elsewhere', keep_disabled='Pack')
    assert plan.can_apply() and plan.selection.enabled == ('Elsewhere',)
    with pytest.raises(ValueError, match='Unknown Mod filename'):
        manager.resolve(keep_enabled='Other')
    (issue,) = manager.resolve(
        keep_enabled='Pack', keep_disabled=['Pack', 'Pack']
    ).resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert not issue.duplicates and not issue.rules and not issue.cycles
    assert [(r.name, r.filename, r.excluded) for r in issue.requirements] == [
        (None, 'Pack', False),
        (None, 'Pack', True),
    ]


def test_provider_lookup_allows_switching_one_of_several_mods() -> None:
    manager = ModManager(
        [
            make_mod_info('Old.zip', make_metadata('Helper')),
            make_mod_info('New.zip', make_metadata('Helper', version='1.1')),
        ],
        disabled='New.zip',
    )
    old, new = manager.graph.providers('Helper')
    off = manager.disable(old.filename)
    assert off.changes.to_disable == ('Old.zip',)
    on = manager.with_selection(off.selection).enable(new.filename, recursive=True)
    assert on.can_apply() and on.selection.enabled == ('New.zip',)


def test_file_pin_is_kept_when_an_entry_has_an_impossible_dependency() -> None:
    manager = ModManager([make_mod_info('Pack', make_metadata('A', 'Missing'))])
    (issue,) = manager.resolve(keep_enabled='Pack').resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert [(r.filename, r.name) for r in issue.requirements] == [('Pack', None), (None, 'Missing')]


def test_combined_exclusion_and_duplicate_retain_the_entire_conflict() -> None:
    manager = ModManager(
        [
            make_mod_info('One.zip', make_metadata('A')),
            make_mod_info('Two.zip', make_metadata('A'), make_metadata('Shared')),
            make_mod_info('Other.zip', make_metadata('B'), make_metadata('Shared')),
            make_mod_info('Unrelated.zip', make_metadata('Shared')),
        ]
    )
    plan = manager.resolve('A', keep_enabled='Other.zip', keep_disabled='One.zip')
    assert not plan.can_apply(allow_issues=True)
    (issue,) = plan.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert [(r.name, r.filename, r.excluded) for r in issue.requirements] == [
        ('A', None, False),
        (None, 'Other.zip', False),
        (None, 'One.zip', True),
    ]
    (duplicate,) = issue.duplicates
    assert duplicate.name == 'Shared'
    assert {duplicate.left.filename, duplicate.right.filename} == {'Two.zip', 'Other.zip'}


def test_custom_rule_and_exclusion_explain_both_failed_candidates() -> None:
    manager = ModManager(
        [
            make_mod_info('One.zip', make_metadata('A')),
            make_mod_info('Two.zip', make_metadata('A'), make_metadata('Shared')),
            make_mod_info('Other.zip', make_metadata('B')),
        ]
    )
    rule = ModConflictRule('Shared', 'B')
    plan = manager.resolve('A', keep_enabled='Other.zip', keep_disabled='One.zip', conflicts=[rule])
    assert not plan.can_apply(allow_issues=True)
    (issue,) = plan.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert issue.rules == (rule,)
    assert [(r.name, r.filename, r.excluded) for r in issue.requirements] == [
        ('A', None, False),
        (None, 'Other.zip', False),
        (None, 'One.zip', True),
    ]
    assert manager.resolve('A', keep_enabled='Other.zip', conflicts=[rule]).can_apply()
    assert manager.resolve('A', keep_enabled='Other.zip', keep_disabled='One.zip').can_apply()
    assert manager.resolve('A', keep_disabled='One.zip', conflicts=[rule]).can_apply()
    assert manager.resolve(
        keep_enabled='Other.zip', keep_disabled='One.zip', conflicts=[rule]
    ).can_apply()


def test_rule_and_cycle_on_alternative_candidates_keep_both_reasons() -> None:
    manager = ModManager(
        [
            make_mod_info('One', make_metadata('A', 'X')),
            make_mod_info('Two', make_metadata('A'), make_metadata('Shared')),
            make_mod_info('Other', make_metadata('B')),
            make_mod_info('X', make_metadata('X', 'A')),
        ]
    )
    rule = ModConflictRule('Shared', 'B')
    (issue,) = manager.resolve(['A', 'B'], conflicts=[rule]).resolution_issues
    assert isinstance(issue, ResolutionConflict) and issue.rules == (rule,)
    (cycle,) = issue.cycles
    assert {p.filename for p in cycle.providers} == {'One', 'X'}


def test_equivalent_missing_requirements_share_one_constraint_but_keep_raw_failures() -> None:
    metadata = make_metadata('A', 'Missing@1.2-preview', 'Missing@1.2', 'Missing@1.2')
    manager = ModManager([make_mod_info('A.zip', metadata)])
    (failure,) = manager.check().loading.issues
    assert tuple(item.spec for item in failure.required) == metadata.dependencies
    (issue,) = manager.resolve('A').resolution_issues
    assert isinstance(issue, ResolutionConflict)
    (requirement,) = (r for r in issue.requirements if r.source is not None)
    assert requirement.spec is metadata.dependencies[0]


def test_repeated_api_declarations_serve_different_roles() -> None:
    manager = ModManager([make_mod_info('A.zip', make_metadata('A', 'API', 'API'))])
    view = manager.inspect()
    (source,) = view.providers('A')
    assert [d.name for d in view.dependencies(source)] == ['Everest', 'API']
    (issue,) = manager.resolve('A').resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert [req.name for req in issue.requirements] == ['A', 'API']


def test_duplicate_secondary_module_preserves_both_file_requests() -> None:
    manager = ModManager(
        [
            make_mod_info('One', make_metadata('A'), make_metadata('Lib')),
            make_mod_info('Two', make_metadata('B'), make_metadata('Lib')),
            make_mod_info('Unused', make_metadata('Lib')),
        ]
    )
    (issue,) = manager.resolve(keep_enabled=['One', 'Two']).resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert {r.filename for r in issue.requirements} == {'One', 'Two'}
    (pair,) = issue.duplicates
    assert pair.name == 'Lib' and {pair.left.filename, pair.right.filename} == {'One', 'Two'}


@pytest.mark.parametrize('optional', [False, True])
def test_fixed_declaration_rejecting_multiple_candidates_is_one_constraint(optional: bool) -> None:
    consumer = (
        make_metadata('Map', optional=('Lib@2.0',)) if optional else make_metadata('Map', 'Lib@2.0')
    )
    manager = ModManager(
        [
            make_mod_info('Map.zip', consumer),
            make_mod_info('First', make_metadata('Lib')),
            make_mod_info('Second', make_metadata('Lib', version='1.2')),
        ],
        disabled=['First', 'Second'],
    )
    plan = manager.resolve('Lib', incremental=True)
    (issue,) = plan.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    (source,) = manager.graph.providers('Map')
    assert issue.requirements == (
        ModRequirement('Lib'),
        ModRequirement(filename='Map.zip', fixed=True),
        ModRequirement(
            'Lib',
            ModuleSpec(name='Lib', version=Version('2.0')),
            source=source,
            optional=optional,
        ),
    )


def test_alternative_cycles_are_sources_of_one_conflict() -> None:
    manager = ModManager(
        [
            make_mod_info('Map', make_metadata('Root', 'Lib')),
            make_mod_info('First', make_metadata('Lib', 'Root')),
            make_mod_info('Second', make_metadata('Lib', 'Root', version='1.2')),
        ]
    )
    (issue,) = manager.resolve('Root').resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert [r.name for r in issue.requirements] == ['Root', 'Lib']
    assert {frozenset(p.filename for p in c.providers) for c in issue.cycles} == {
        frozenset({'Map', 'First'}),
        frozenset({'Map', 'Second'}),
    }


def test_required_cycles_backtrack_without_excluding_an_entire_version() -> None:
    m = ModManager(
        [
            make_mod_info('An', make_metadata('A', 'B', version='1.1')),
            make_mod_info('Ao', make_metadata('A')),
            make_mod_info('Bn', make_metadata('B', 'C', version='1.1')),
            make_mod_info('Bo', make_metadata('B')),
            make_mod_info('C', make_metadata('C', 'A')),
        ]
    )
    for targets, files, expected in [
        (['A', 'B', 'C'], (), ('An', 'Bo', 'C')),
        (['B', 'C'], ('An',), ('An', 'Bo', 'C')),
        (['A', 'C'], ('Bn',), ('Ao', 'Bn', 'C')),
    ]:
        plan = m.resolve(targets, keep_enabled=files)
        assert plan.can_apply() and plan.selection.enabled == expected
    blocked = m.resolve('C', keep_enabled=['An', 'Bn'], max_cycle_rounds=2)
    assert not blocked.can_apply(allow_issues=True)
    (issue,) = blocked.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    (cycle,) = issue.cycles
    assert isinstance(cycle, ResolutionCycle)
    assert len(cycle.providers) == 3
    assert all(
        p.metadata.dependencies[0].name == cycle.providers[(i + 1) % 3].name
        for i, p in enumerate(cycle.providers)
    )
    assert [i.kind for i in blocked.issues] == ['cycle'] * 3


def test_cycle_round_limit_can_be_raised_for_one_request() -> None:
    # All 6 x 6 pairs form a cycle. The first viable candidate is the older A alone.
    mods = [
        make_mod_info(f'{name}{i}', make_metadata(name, dep, version=f'1.{i}'))
        for name, dep in [('A', 'B'), ('B', 'A')]
        for i in range(1, 7)
    ]
    manager = ModManager([*mods, make_mod_info('A0', make_metadata('A'))])
    limited = manager.resolve('A', max_cycle_rounds=36)
    assert limited.resolution_issues == (ResolutionLimit(36),)
    assert not limited.can_apply(allow_issues=True)
    plan = manager.resolve('A', max_cycle_rounds=37)
    assert plan.can_apply() and plan.selection.enabled == ('A0',)
    assert manager.resolve('A').resolution_issues == (ResolutionLimit(32),)


def test_cycle_round_limit_requires_positive_integer_and_recursive_activation() -> None:
    manager = ModManager([make_mod_info('A.zip', make_metadata('A'))])
    for limit in (0, -1, True):
        with pytest.raises(ValueError, match='max_cycle_rounds'):
            manager.resolve('A', max_cycle_rounds=limit)
    with pytest.raises(ValueError, match='recursive'):
        manager.enable('A.zip', max_cycle_rounds=1)
    assert manager.resolve('A', max_cycle_rounds=1).can_apply()


def test_loading_feedback_retries_versions_for_both_profiles_and_incremental_activation() -> None:
    manager = ModManager(
        [
            make_mod_info('Core', make_metadata('EverestCore')),
            make_mod_info(
                'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
            ),
            make_mod_info('Low', make_metadata('Consumer')),
        ],
        disabled=['High', 'Low'],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    assert manager.resolve('Consumer').selection.enabled == ('High',)
    for plan in (
        manager.resolve(['Consumer', 'EverestCore']),
        manager.resolve('Consumer', incremental=True),
    ):
        assert plan.can_apply() and plan.selection.enabled == ('Core', 'Low')
    limited = manager.resolve('Consumer', incremental=True, max_cycle_rounds=1)
    assert limited.resolution_issues == (ResolutionLimit(1),)
    pinned = manager.resolve('EverestCore', keep_enabled='High')
    assert not pinned.can_apply() and pinned.issues[0].kind == 'version'


@pytest.mark.parametrize('requirements', [(), ('EverestCore@1.5',)])
def test_loading_feedback_skips_independent_version_choices(requirements: tuple[str, ...]) -> None:
    independent = [f'Mod{i}' for i in range(5)]
    mods = [
        make_mod_info('Core', make_metadata('EverestCore')),
        make_mod_info(
            'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
        ),
        make_mod_info('Low', make_metadata('Consumer')),
    ]
    mods.extend(
        make_mod_info(f'{name}-{version}', make_metadata(name, *requirements, version=version))
        for name in independent
        for version in ('1.0', '1.1')
    )
    manager = ModManager(mods, builtin_versions=BuiltinVersions(mod_loader=Version('1.6')))
    plan = manager.resolve(['Consumer', 'EverestCore', *independent], max_cycle_rounds=2)
    assert plan.can_apply()
    assert plan.selection.enabled_set == {'Core', 'Low'} | {f'{name}-1.1' for name in independent}
    pinned = manager.resolve(['EverestCore', *independent], keep_enabled='High', max_cycle_rounds=1)
    assert not pinned.resolution_issues and pinned.issues[0].kind == 'version'


def test_loading_feedback_keeps_links_through_unselected_siblings() -> None:
    manager = ModManager(
        [
            make_mod_info('Consumer', make_metadata('Consumer', optional=('EverestCore@1.9',))),
            make_mod_info('Core', make_metadata('EverestCore', optional=('Gate',))),
            make_mod_info('High', make_metadata('Helper', version='1.2')),
            make_mod_info('Low', make_metadata('Helper'), make_metadata('Gate', 'Consumer')),
        ],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    # Only the unselected version of Helper provides Gate, which changes Core's wait.
    assert not manager.resolve(['Consumer', 'EverestCore'], keep_enabled='High').can_apply()
    plan = manager.resolve(['Consumer', 'EverestCore', 'Helper'], max_cycle_rounds=2)
    assert plan.can_apply() and plan.selection.enabled == ('Consumer', 'Core', 'Low')


def test_loading_feedback_allows_same_pair_when_a_third_choice_changes_registration() -> None:
    manager = ModManager(
        [
            make_mod_info('Consumer', make_metadata('Consumer', optional=('EverestCore@1.9',))),
            make_mod_info('Core', make_metadata('EverestCore', 'Helper')),
            make_mod_info('High', make_metadata('Helper', version='1.2')),
            make_mod_info('Low', make_metadata('Helper', 'Consumer')),
        ],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    plan = manager.resolve(['Consumer', 'EverestCore'])
    assert plan.can_apply() and plan.selection.enabled == ('Consumer', 'Core', 'Low')


def test_incremental_exclusion_cannot_silently_override_a_fixed_mod() -> None:
    manager = ModManager(
        [
            make_mod_info('Held.zip', make_metadata('Installed')),
            make_mod_info('New.zip', make_metadata('New')),
        ],
        disabled='New.zip',
    )
    assert manager.resolve('New', keep_disabled='Held.zip').selection.enabled == ('New.zip',)
    plan = manager.resolve('New', incremental=True, keep_disabled='Held.zip')
    assert not plan.can_apply(allow_issues=True)
    (issue,) = plan.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert {r.filename for r in issue.requirements if r.fixed} == {'Held.zip'}
    assert {r.filename for r in issue.requirements if r.excluded} == {'Held.zip'}


def test_incremental_retries_only_new_failures_in_fixed_mods() -> None:
    manager = ModManager(
        [
            make_mod_info('Broken', make_metadata('Unrelated', 'Missing')),
            make_mod_info('Map', make_metadata('Consumer', optional=('EverestCore@1.9',))),
            make_mod_info(
                'High', make_metadata('Helper', version='1.2'), make_metadata('EverestCore')
            ),
            make_mod_info('Low', make_metadata('Helper')),
        ],
        disabled=['Map', 'High', 'Low'],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    plan = manager.resolve('Helper', incremental=True, max_cycle_rounds=1)
    assert not plan.resolution_issues and plan.changes.to_enable == ('High',)
    baseline = manager.with_selection(manager.enable('Map').selection)
    plan = baseline.resolve('Helper', incremental=True, max_cycle_rounds=2)
    assert not plan.resolution_issues and plan.changes.to_enable == ('Low',)
    assert [issue.name for issue in plan.issues] == ['Unrelated']


def test_existing_blocker_does_not_expand_retries_for_a_new_failure() -> None:
    independent = [f'Mod{i}' for i in range(5)]
    mods = [
        make_mod_info('Broken', make_metadata('Broken', 'Missing', optional=tuple(independent))),
        make_mod_info('Core', make_metadata('EverestCore')),
        make_mod_info(
            'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
        ),
        make_mod_info('Low', make_metadata('Consumer')),
    ]
    mods.extend(
        make_mod_info(f'{name}-{version}', make_metadata(name, version=version))
        for name in independent
        for version in ('1.0', '1.1')
    )
    manager = ModManager(
        mods,
        disabled=[m.filename for m in mods[2:]],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    plan = manager.resolve(['Consumer', *independent], incremental=True, max_cycle_rounds=2)
    assert not plan.resolution_issues
    assert [i.name for i in plan.issues] == ['Broken']
    assert plan.selection.enabled_set == {'Broken', 'Core', 'Low'} | {
        f'{name}-1.1' for name in independent
    }


def test_existing_blocker_still_connects_choices_that_change_registration_order() -> None:
    # The only path from Core to Helper goes through the already blocked mod.
    # The optional cycle in Low delays Core long enough for Consumer to register.
    manager = ModManager(
        [
            make_mod_info('Map', make_metadata('Consumer', optional=('EverestCore@1.9',))),
            make_mod_info('Core', make_metadata('EverestCore', optional=('Broken',))),
            make_mod_info('Broken', make_metadata('Broken', 'Missing', optional=('Helper',))),
            make_mod_info('High', make_metadata('Helper', version='1.2')),
            make_mod_info(
                'Low',
                make_metadata('Helper', optional=('Inner',)),
                make_metadata('Inner', optional=('Helper',)),
            ),
        ],
        disabled=['Map', 'High', 'Low'],
        builtin_versions=BuiltinVersions(mod_loader=Version('1.6')),
    )
    plan = manager.resolve(['Consumer', 'Helper'], incremental=True, max_cycle_rounds=2)
    assert not plan.resolution_issues and plan.changes.to_enable == ('Map', 'Low')
    assert [i.name for i in plan.issues] == ['Broken']


def test_three_names_with_repeated_versions_match_exhaustive_loading() -> None:
    # Each of the six providers independently chooses whether it needs the next name.
    for mask in product([False, True], repeat=6):
        pairs = []
        for i, (name, successor) in enumerate(zip('ABC', 'BCA', strict=True)):
            pair = [
                make_mod_info(
                    f'{name}-{j}',
                    make_metadata(
                        name, *([successor] if mask[2 * i + j] else []), version=f'1.{j}'
                    ),
                )
                for j in range(2)
            ]
            pairs.append(pair)
        valid = {
            tuple(p.filename for p in group)
            for group in product(*pairs)
            if not resolve_mod_loading(group).issues
        }
        m = ModManager([p for pair in pairs for p in pair])
        plan = m.resolve(['A', 'B', 'C'])
        assert plan.can_apply() == bool(valid), mask
        if valid:
            assert plan.selection.enabled in valid, mask
