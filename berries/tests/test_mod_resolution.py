"""Public constraint and policy interfaces. Each request is an independent preview."""

from itertools import product

import pytest
from pysat.solvers import Solver

from berries.game.everest import Dependency, Version
from berries.game.mods import (
    ModConflict,
    ModManager,
    ModRequirement,
    ResolutionConflict,
    ResolutionCycle,
    ResolutionLimit,
    resolve_mod_loading,
)
from test_support.mod_factory import make_installed_mod, make_metadata


def test_choose_only_required_files_including_versioned_profile_roots() -> None:
    manager = ModManager(
        [
            make_installed_mod('Map', make_metadata('A', 'B', optional=('Extra',))),
            make_installed_mod('Low', make_metadata('B', 'Unused')),
            make_installed_mod('High', make_metadata('B', 'Left', 'Right', version='1.1')),
            make_installed_mod('Left', make_metadata('Left')),
            make_installed_mod('Right', make_metadata('Right')),
            make_installed_mod('Unused', make_metadata('Unused')),
            make_installed_mod('Extra', make_metadata('Extra')),
        ]
    )
    plan = manager.resolve('A')
    assert plan.can_apply() and plan.selection.enabled == ('Map', 'High', 'Left', 'Right')
    assert manager.resolve('A', keep_disabled='Right').selection.enabled == ('Map', 'Low', 'Unused')
    assert manager.resolve('A', keep_enabled=['file:Low', 'Extra']).selection.enabled == (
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
    assert not manager.resolve('A', keep_disabled='B').can_apply(allow_issues=True)
    dep = Dependency(name='B', version=Version.parse('1.1'))
    assert manager.resolve(dep).selection.enabled == ('High', 'Left', 'Right')
    assert not manager.resolve(dep, keep_disabled='file:High').can_apply()
    unknown = manager.resolve(Dependency(name='Uninstalled'))
    assert not unknown.can_apply() and not unknown.selection.enabled
    (failure,) = unknown.resolution_issues
    assert failure == ResolutionConflict(
        requirements=(ModRequirement('Uninstalled', Dependency(name='Uninstalled')),)
    )
    assert not manager.graph.providers('Uninstalled')


@pytest.mark.parametrize(
    ('excluded', 'selected', 'expected_calls'),
    [((), 'High', 2), (('file:High',), 'Low', 3)],
)
def test_shared_dependency_reuses_one_sat_choice(
    monkeypatch: pytest.MonkeyPatch, excluded: tuple[str, ...], selected: str, expected_calls: int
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
    mods = [make_installed_mod(name, make_metadata(name, 'Lib')) for name in targets]
    mods.append(make_installed_mod('Low', make_metadata('Lib')))
    mods.append(make_installed_mod('High', make_metadata('Lib', version='1.2')))
    plan = ModManager(mods).resolve(targets, keep_disabled=excluded)
    assert plan.can_apply() and plan.selection.enabled_set == set(targets) | {selected}
    assert calls == expected_calls


def test_soft_conflict_matching_is_independent_of_enforcement() -> None:
    m = ModManager(
        [
            make_installed_mod('A.zip', make_metadata('A')),
            make_installed_mod('B-v1', make_metadata('B')),
            make_installed_mod('B-v2', make_metadata('B', version='1.2')),
            make_installed_mod('C.zip', make_metadata('C')),
        ],
        disabled='B-v1',
    )
    new = Dependency(name='B', version=Version.parse('1.2'))
    rule = ModConflict(('A', new, 'file:C.zip'), 'Prefer an earlier B when A and C are active.')
    absent = ModConflict(('A', 'Unknown'), 'Does not apply')
    view = m.inspect()
    assert view.conflicts([rule, absent]) == [rule] and not view.issues
    assert m.resolve(['A', 'B', 'C']).can_apply()
    p = m.resolve(['A', 'B', 'C'], conflicts=[rule])
    assert p.can_apply() and p.selection.enabled == ('A.zip', 'B-v1', 'C.zip')
    assert not m.with_selection(p.selection).inspect().conflicts([rule])
    assert m.resolve(['A', 'B'], conflicts=[rule]).selection.enabled == ('A.zip', 'B-v2')
    blocked = m.resolve(['A', new, 'C'], conflicts=[rule])
    assert not blocked.can_apply(allow_issues=True)
    (issue,) = blocked.resolution_issues
    assert isinstance(issue, ResolutionConflict) and issue.rules == (rule,)
    assert [r.name for r in issue.requirements] == ['A', 'B', 'C']
    assert m.selection.enabled == ('A.zip', 'B-v2', 'C.zip')
    with pytest.raises(ValueError):
        ModConflict(('A',), 'no pair')


def test_conflicts_account_for_whole_package_and_multiple_providers() -> None:
    m = ModManager(
        [
            make_installed_mod('Together', make_metadata('A'), make_metadata('X')),
            make_installed_mod('B1', make_metadata('B')),
            make_installed_mod('B2', make_metadata('B')),
        ]
    )
    pair = ModConflict(('X', 'B'), 'Cannot combine')
    assert not m.resolve(['A', 'B'], conflicts=[pair]).can_apply()
    assert not m.resolve('A', conflicts=[ModConflict(('A', 'X'), 'In same file')]).can_apply()
    assert not m.resolve('A', keep_disabled='X').can_apply()
    assert not m.resolve('file:Together', keep_disabled='file:Together').can_apply()
    assert m.resolve([], conflicts=[pair]).can_apply()


def test_automatic_disable_is_an_explicit_choice_and_cannot_override_retained_consumers() -> None:
    m = ModManager(
        [
            make_installed_mod('A', make_metadata('A')),
            make_installed_mod('B', make_metadata('B')),
            make_installed_mod('C', make_metadata('C', 'B')),
        ],
        disabled='A',
    )
    rule = ModConflict(('A', 'B'), 'A and B cannot coexist')
    warning = m.enable('A', recursive=True)
    assert warning.can_apply() and not warning.changes.to_disable
    assert m.with_selection(warning.selection).inspect().conflicts([rule]) == [rule]
    blocked = m.resolve('A', keep_enabled='C', keep_disabled='B', conflicts=[rule])
    assert not blocked.can_apply()
    off = m.disable('B', dependents=True)
    change = m.resolve('A', keep_enabled=off.selection.enabled, keep_disabled='B', conflicts=[rule])
    assert change.can_apply()
    assert change.changes.to_disable == ('B', 'C') and change.changes.to_enable == ('A',)


def test_optional_expansion_leaves_missing_optional_uninstalled() -> None:
    m = ModManager(
        [
            make_installed_mod('A', make_metadata('A', optional=('B', 'Missing'))),
            make_installed_mod('B', make_metadata('B', 'C')),
            make_installed_mod('C', make_metadata('C')),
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
            make_installed_mod('A', make_metadata('A', 'B', 'X')),
            make_installed_mod('B', make_metadata('B', 'Y', 'Z@2.0')),
            make_installed_mod('Z', make_metadata('Z')),
            make_installed_mod('Other', make_metadata('Other', 'X@1.1')),
        ]
    )
    rule = ModConflict(('A', 'Other'), 'pair')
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


@pytest.mark.parametrize('exclude', ['Helper', 'file:Pack'])
def test_exclusion_reports_required_secondary_module(exclude: str) -> None:
    manager = ModManager(
        [
            make_installed_mod('Map', make_metadata('Root', 'Helper')),
            make_installed_mod('Pack', make_metadata('Other'), make_metadata('Helper')),
        ]
    )
    (issue,) = manager.resolve('Root', keep_disabled=exclude).resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert any(r.excluded and r.filename == 'Pack' for r in issue.requirements)
    assert any(
        r.source and r.source.name == 'Root' and r.name == 'Helper' for r in issue.requirements
    )


def test_exclusion_tracks_each_explicitly_disabled_candidate() -> None:
    manager = ModManager(
        [
            make_installed_mod('Map', make_metadata('Root', 'Helper')),
            make_installed_mod('One', make_metadata('A'), make_metadata('Helper')),
            make_installed_mod('Two', make_metadata('B'), make_metadata('Helper')),
        ]
    )
    (issue,) = manager.resolve('Root', keep_disabled=['file:One', 'file:Two']).resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert any(r.name == 'Helper' and r.source is not None for r in issue.requirements)
    assert {r.filename for r in issue.requirements if r.excluded} == {'One', 'Two'}


def test_file_conflict_keeps_all_exclusions_and_ignores_unrelated_namesake() -> None:
    manager = ModManager(
        [
            make_installed_mod('Pack', make_metadata('Other'), make_metadata('Helper')),
            make_installed_mod('Elsewhere', make_metadata('Pack')),
        ]
    )
    (issue,) = manager.resolve(
        'file:Pack', keep_disabled=['Helper', 'Other', 'file:Pack']
    ).resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert not issue.duplicates and not issue.rules and not issue.cycles
    assert [(r.name, r.filename, r.excluded) for r in issue.requirements] == [
        (None, 'Pack', False),
        ('Helper', 'Pack', True),
        ('Other', 'Pack', True),
        (None, 'Pack', True),
    ]


def test_file_pin_is_kept_when_an_entry_has_an_impossible_dependency() -> None:
    manager = ModManager([make_installed_mod('Pack', make_metadata('A', 'Missing'))])
    (issue,) = manager.resolve('file:Pack').resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert [(r.filename, r.name) for r in issue.requirements] == [('Pack', None), (None, 'Missing')]


def test_combined_exclusion_and_duplicate_retain_the_entire_conflict() -> None:
    manager = ModManager(
        [
            make_installed_mod('One.zip', make_metadata('A')),
            make_installed_mod('Two.zip', make_metadata('A'), make_metadata('Shared')),
            make_installed_mod('Other.zip', make_metadata('B'), make_metadata('Shared')),
            make_installed_mod('Unrelated.zip', make_metadata('Shared')),
        ]
    )
    plan = manager.resolve(['A', 'file:Other.zip'], keep_disabled='file:One.zip')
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
            make_installed_mod('One.zip', make_metadata('A')),
            make_installed_mod('Two.zip', make_metadata('A'), make_metadata('Shared')),
            make_installed_mod('Other.zip', make_metadata('B')),
        ]
    )
    rule = ModConflict(('Shared', 'B'), 'Cannot combine Shared and B')
    targets = ['A', 'file:Other.zip']
    plan = manager.resolve(targets, keep_disabled='file:One.zip', conflicts=[rule])
    assert not plan.can_apply(allow_issues=True)
    (issue,) = plan.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    assert issue.rules == (rule,)
    assert [(r.name, r.filename, r.excluded) for r in issue.requirements] == [
        ('A', None, False),
        (None, 'Other.zip', False),
        (None, 'One.zip', True),
    ]
    assert manager.resolve(targets, conflicts=[rule]).can_apply()
    assert manager.resolve(targets, keep_disabled='file:One.zip').can_apply()
    for target in targets:
        assert manager.resolve(target, keep_disabled='file:One.zip', conflicts=[rule]).can_apply()


def test_rule_and_cycle_on_alternative_candidates_keep_both_reasons() -> None:
    manager = ModManager(
        [
            make_installed_mod('One', make_metadata('A', 'X')),
            make_installed_mod('Two', make_metadata('A'), make_metadata('Shared')),
            make_installed_mod('Other', make_metadata('B')),
            make_installed_mod('X', make_metadata('X', 'A')),
        ]
    )
    rule = ModConflict(('Shared', 'B'), 'Cannot combine Shared and B')
    (issue,) = manager.resolve(['A', 'B'], conflicts=[rule]).resolution_issues
    assert isinstance(issue, ResolutionConflict) and issue.rules == (rule,)
    (cycle,) = issue.cycles
    assert {p.filename for p in cycle.providers} == {'One', 'X'}


def test_duplicate_secondary_module_preserves_both_file_requests() -> None:
    manager = ModManager(
        [
            make_installed_mod('One', make_metadata('A'), make_metadata('Lib')),
            make_installed_mod('Two', make_metadata('B'), make_metadata('Lib')),
            make_installed_mod('Unused', make_metadata('Lib')),
        ]
    )
    (issue,) = manager.resolve(['file:One', 'file:Two']).resolution_issues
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
            make_installed_mod('Map.zip', consumer),
            make_installed_mod('First', make_metadata('Lib')),
            make_installed_mod('Second', make_metadata('Lib', version='1.2')),
        ],
        disabled=['First', 'Second'],
    )
    plan = manager.enable('Lib', recursive=True)
    (issue,) = plan.resolution_issues
    assert isinstance(issue, ResolutionConflict)
    (source,) = manager.graph.providers('Map')
    assert issue.requirements == (
        ModRequirement('Lib'),
        ModRequirement(filename='Map.zip', fixed=True),
        ModRequirement(
            'Lib',
            Dependency(name='Lib', version=Version.parse('2.0')),
            source=source,
            optional=optional,
        ),
    )


def test_alternative_cycles_are_sources_of_one_conflict() -> None:
    manager = ModManager(
        [
            make_installed_mod('Map', make_metadata('Root', 'Lib')),
            make_installed_mod('First', make_metadata('Lib', 'Root')),
            make_installed_mod('Second', make_metadata('Lib', 'Root', version='1.2')),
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
            make_installed_mod('An', make_metadata('A', 'B', version='1.1')),
            make_installed_mod('Ao', make_metadata('A')),
            make_installed_mod('Bn', make_metadata('B', 'C', version='1.1')),
            make_installed_mod('Bo', make_metadata('B')),
            make_installed_mod('C', make_metadata('C', 'A')),
        ]
    )
    for targets, expected in [
        (['A', 'B', 'C'], ('An', 'Bo', 'C')),
        (['file:An', 'B', 'C'], ('An', 'Bo', 'C')),
        (['A', 'file:Bn', 'C'], ('Ao', 'Bn', 'C')),
    ]:
        plan = m.resolve(targets)
        assert plan.can_apply() and plan.selection.enabled == expected
    blocked = m.resolve(['file:An', 'file:Bn', 'C'], max_cycle_rounds=2)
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
    packages = [
        make_installed_mod(f'{name}{i}', make_metadata(name, dep, version=f'1.{i}'))
        for name, dep in [('A', 'B'), ('B', 'A')]
        for i in range(1, 7)
    ]
    manager = ModManager([*packages, make_installed_mod('A0', make_metadata('A'))])
    limited = manager.resolve('A', max_cycle_rounds=36)
    assert limited.resolution_issues == (ResolutionLimit(36),)
    assert not limited.can_apply(allow_issues=True)
    plan = manager.resolve('A', max_cycle_rounds=37)
    assert plan.can_apply() and plan.selection.enabled == ('A0',)
    assert manager.resolve('A').resolution_issues == (ResolutionLimit(32),)


def test_cycle_round_limit_requires_positive_integer_and_recursive_activation() -> None:
    manager = ModManager([make_installed_mod('A.zip', make_metadata('A'))])
    for limit in (0, -1, True):
        with pytest.raises(ValueError, match='max_cycle_rounds'):
            manager.resolve('A', max_cycle_rounds=limit)
    with pytest.raises(ValueError, match='recursive'):
        manager.enable('A', max_cycle_rounds=1)
    assert manager.resolve('A', max_cycle_rounds=1).can_apply()


def test_loading_feedback_retries_versions_for_both_profiles_and_incremental_activation() -> None:
    manager = ModManager(
        [
            make_installed_mod('Core', make_metadata('EverestCore')),
            make_installed_mod(
                'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
            ),
            make_installed_mod('Low', make_metadata('Consumer')),
        ],
        disabled=['High', 'Low'],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    assert manager.resolve('Consumer').selection.enabled == ('High',)
    for plan in (
        manager.resolve(['Consumer', 'EverestCore']),
        manager.enable('Consumer', recursive=True),
    ):
        assert plan.can_apply() and plan.selection.enabled == ('Core', 'Low')
    limited = manager.enable('Consumer', recursive=True, max_cycle_rounds=1)
    assert limited.resolution_issues == (ResolutionLimit(1),)
    pinned = manager.resolve(['file:High', 'EverestCore'])
    assert not pinned.can_apply() and pinned.issues[0].kind == 'version'


@pytest.mark.parametrize('requirements', [(), ('EverestCore@1.5',)])
def test_loading_feedback_skips_independent_version_choices(requirements: tuple[str, ...]) -> None:
    independent = [f'Mod{i}' for i in range(5)]
    mods = [
        make_installed_mod('Core', make_metadata('EverestCore')),
        make_installed_mod(
            'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
        ),
        make_installed_mod('Low', make_metadata('Consumer')),
    ]
    mods.extend(
        make_installed_mod(f'{name}-{version}', make_metadata(name, *requirements, version=version))
        for name in independent
        for version in ('1.0', '1.1')
    )
    manager = ModManager(mods, builtin_versions={'Everest': Version.parse('1.6')})
    plan = manager.resolve(['Consumer', 'EverestCore', *independent], max_cycle_rounds=2)
    assert plan.can_apply()
    assert plan.selection.enabled_set == {'Core', 'Low'} | {f'{name}-1.1' for name in independent}
    pinned = manager.resolve(['file:High', 'EverestCore', *independent], max_cycle_rounds=1)
    assert not pinned.resolution_issues and pinned.issues[0].kind == 'version'


def test_loading_feedback_keeps_links_through_unselected_siblings() -> None:
    manager = ModManager(
        [
            make_installed_mod(
                'Consumer', make_metadata('Consumer', optional=('EverestCore@1.9',))
            ),
            make_installed_mod('Core', make_metadata('EverestCore', optional=('Gate',))),
            make_installed_mod('High', make_metadata('Helper', version='1.2')),
            make_installed_mod('Low', make_metadata('Helper'), make_metadata('Gate', 'Consumer')),
        ],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    # Only the unselected version of Helper provides Gate, which changes Core's wait.
    assert not manager.resolve(['Consumer', 'EverestCore', 'file:High']).can_apply()
    plan = manager.resolve(['Consumer', 'EverestCore', 'Helper'], max_cycle_rounds=2)
    assert plan.can_apply() and plan.selection.enabled == ('Consumer', 'Core', 'Low')


def test_loading_feedback_allows_same_pair_when_a_third_choice_changes_registration() -> None:
    manager = ModManager(
        [
            make_installed_mod(
                'Consumer', make_metadata('Consumer', optional=('EverestCore@1.9',))
            ),
            make_installed_mod('Core', make_metadata('EverestCore', 'Helper')),
            make_installed_mod('High', make_metadata('Helper', version='1.2')),
            make_installed_mod('Low', make_metadata('Helper', 'Consumer')),
        ],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    plan = manager.resolve(['Consumer', 'EverestCore'])
    assert plan.can_apply() and plan.selection.enabled == ('Consumer', 'Core', 'Low')


def test_incremental_retries_only_new_failures_in_fixed_packages() -> None:
    manager = ModManager(
        [
            make_installed_mod('Broken', make_metadata('Unrelated', 'Missing')),
            make_installed_mod('Map', make_metadata('Consumer', optional=('EverestCore@1.9',))),
            make_installed_mod(
                'High', make_metadata('Helper', version='1.2'), make_metadata('EverestCore')
            ),
            make_installed_mod('Low', make_metadata('Helper')),
        ],
        disabled=['Map', 'High', 'Low'],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    plan = manager.enable('Helper', recursive=True, max_cycle_rounds=1)
    assert not plan.resolution_issues and plan.changes.to_enable == ('High',)
    baseline = manager.with_selection(manager.enable('Consumer').selection)
    plan = baseline.enable('Helper', recursive=True, max_cycle_rounds=2)
    assert not plan.resolution_issues and plan.changes.to_enable == ('Low',)
    assert [issue.name for issue in plan.issues] == ['Unrelated']


def test_existing_blocker_does_not_expand_retries_for_a_new_failure() -> None:
    independent = [f'Mod{i}' for i in range(5)]
    mods = [
        make_installed_mod(
            'Broken', make_metadata('Broken', 'Missing', optional=tuple(independent))
        ),
        make_installed_mod('Core', make_metadata('EverestCore')),
        make_installed_mod(
            'High', make_metadata('Consumer', optional=('EverestCore@1.9',), version='1.2')
        ),
        make_installed_mod('Low', make_metadata('Consumer')),
    ]
    mods.extend(
        make_installed_mod(f'{name}-{version}', make_metadata(name, version=version))
        for name in independent
        for version in ('1.0', '1.1')
    )
    manager = ModManager(
        mods,
        disabled=[m.filename for m in mods[2:]],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    plan = manager.enable(['Consumer', *independent], recursive=True, max_cycle_rounds=2)
    assert not plan.resolution_issues
    assert [i.name for i in plan.issues] == ['Broken']
    assert plan.selection.enabled_set == {'Broken', 'Core', 'Low'} | {
        f'{name}-1.1' for name in independent
    }


def test_existing_blocker_still_connects_choices_that_change_registration_order() -> None:
    # The only path from Core to Helper goes through the already blocked package.
    # The optional cycle in Low delays Core long enough for Consumer to register.
    manager = ModManager(
        [
            make_installed_mod('Map', make_metadata('Consumer', optional=('EverestCore@1.9',))),
            make_installed_mod('Core', make_metadata('EverestCore', optional=('Broken',))),
            make_installed_mod('Broken', make_metadata('Broken', 'Missing', optional=('Helper',))),
            make_installed_mod('High', make_metadata('Helper', version='1.2')),
            make_installed_mod(
                'Low',
                make_metadata('Helper', optional=('Inner',)),
                make_metadata('Inner', optional=('Helper',)),
            ),
        ],
        disabled=['Map', 'High', 'Low'],
        builtin_versions={'Everest': Version.parse('1.6')},
    )
    plan = manager.enable(['Consumer', 'Helper'], recursive=True, max_cycle_rounds=2)
    assert not plan.resolution_issues and plan.changes.to_enable == ('Map', 'Low')
    assert [i.name for i in plan.issues] == ['Broken']


def test_three_names_with_repeated_versions_match_exhaustive_loading() -> None:
    # Each of the six providers independently chooses whether it needs the next name.
    for mask in product([False, True], repeat=6):
        pairs = []
        for i, (name, successor) in enumerate(zip('ABC', 'BCA', strict=True)):
            pair = [
                make_installed_mod(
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
