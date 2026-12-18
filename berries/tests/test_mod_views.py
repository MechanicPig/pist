"""Inventory, declaration and registered views of the same local installation."""

import pytest

from berries.game.everest import Version
from berries.game.mods import ModManager
from test_support.mod_factory import make_installed_mod, make_metadata


def test_view_keeps_candidates_and_manifest_entries_distinct(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from berries.game.mods import management

    bundle = make_installed_mod(
        'Pack.zip',
        make_metadata('A', 'H'),
        make_metadata('B', 'Missing'),
        make_metadata('A', 'Other'),
    )
    manager = ModManager(
        [
            bundle,
            make_installed_mod('H.zip', make_metadata('H')),
            make_installed_mod('Old.zip', make_metadata('A', 'Absent')),
        ],
        disabled='Old.zip',
    )
    view = manager.inspect()
    early = ModManager([manager.mods['H.zip'], bundle]).inspect()
    monkeypatch.delattr(management, 'resolve_mod_loading')
    first, second, third = view.providers('A')
    assert view.duplicates == {'A': (first, second, third)}
    assert [r.name for r in view.modules] == ['A', 'B', 'A', 'H', 'A']
    assert view[first].loaded and view[second].enabled and not view[second].loaded
    assert not view[third].enabled
    assert [view.dependencies(p)[0].name for p in view.providers('A')] == ['H', 'Other', 'Absent']
    assert [d.provider for d in manager.iter_dependencies('A')] == [first, second, third]
    assert set(view.missing) == {'Missing', 'Other', 'Absent'}
    # When the first A is still waiting for H, the other A joins the delayed queue.
    assert [i.kind for i in view[second].issues] == ['missing']
    assert [i.kind for i in early[second].issues] == ['duplicate']
    assert view.issues == view.check.issues
    assert [p.name for p in view.roots(scope='loaded')] == ['A']


def test_inventory_gaps_preserve_versions_and_exclude_optional_and_engine() -> None:
    m = ModManager(
        [
            make_installed_mod(
                'A', make_metadata('A', 'API@1.6', 'X', 'Y@2.0', 'Z', optional=('Maybe',))
            ),
            make_installed_mod('B', make_metadata('B', 'X@1.4', 'EverestCore')),
            make_installed_mod('Y', make_metadata('Y')),
            make_installed_mod('Z', make_metadata('Z')),
        ],
        disabled=('B', 'Z'),
        builtin_versions={'Everest': Version.parse('1.5')},
    )
    v = m.inspect()
    assert list(v.missing) == ['X']
    assert [(r.source.name, r.dependency.version) for r in v.missing['X']] == [
        ('A', None),
        ('B', Version.parse('1.4')),
    ]
    assert list(v.gaps()) == ['X', 'Y']
    assert list(v.gaps(include_optional=True)) == ['X', 'Y', 'Maybe']
    assert len(v.gaps(scope='enabled')['X']) == 1
    a = v.providers('A')[0]
    core, x, y, z, maybe = v.dependencies(a)
    assert core.name == 'Everest' and core.dependency.name == 'API'
    assert core.current_version == Version.parse('1.5') and core.state == 'version'
    assert y.current_version == Version.parse('1.0') and not y.compatible
    assert z.compatible == z.providers and z.state == 'disabled'
    assert x.state == 'missing' and maybe.optional and maybe.state == 'missing'
    assert not v.gaps(scope='loaded')


def test_view_reverse_scope_tracks_actual_binding_and_subsequent_health_causes() -> None:
    m = ModManager(
        [
            make_installed_mod('A', make_metadata('A', 'H', 'B', optional=('H',))),
            make_installed_mod('B', make_metadata('B', 'Missing')),
            make_installed_mod('H1', make_metadata('H')),
            make_installed_mod('H2', make_metadata('H')),
            make_installed_mod('C', make_metadata('C', 'H')),
            make_installed_mod('Off', make_metadata('Off', 'H')),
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


def test_roots_ignore_optional_and_out_of_scope_consumers() -> None:
    view = ModManager(
        [
            make_installed_mod('A', make_metadata('A', optional=('H',))),
            make_installed_mod('H', make_metadata('H')),
            make_installed_mod('Off', make_metadata('Off', 'H')),
        ],
        disabled='Off',
    ).inspect()
    assert [p.name for p in view.roots()] == ['A', 'Off']
    assert [p.name for p in view.roots(scope='enabled')] == ['A', 'H']
    assert [p.name for p in view.roots(scope='loaded')] == ['A', 'H']


def test_orphans_have_explicit_removal_context_and_reasons() -> None:
    m = ModManager(
        [
            make_installed_mod('A', make_metadata('A', 'H', 'Shared')),
            make_installed_mod('B', make_metadata('B', 'Shared')),
            make_installed_mod('H', make_metadata('H', 'Nested')),
            make_installed_mod('Nested', make_metadata('Nested')),
            make_installed_mod('Shared', make_metadata('Shared')),
        ],
        disabled='B',
    )
    v = m.inspect()
    reasons = v.orphans('A')
    assert list(reasons) == ['H', 'Nested']
    assert [d.source.name for d in reasons['Nested']] == ['H']
    assert (
        tuple(v.orphans('A', scope='enabled'))
        == m.disable_impact('A').orphaned
        == ('H', 'Nested', 'Shared')
    )
    with pytest.raises(ValueError, match='Unknown'):
        v.orphans('nope')
