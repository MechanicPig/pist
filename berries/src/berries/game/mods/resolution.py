"""Select a feasible set of files, then project only the requested dependency closure."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

import nographs as nog
lazy from pysat.solvers import Solver

from .constraints import (
    Constraint,
    DuplicateProviders,
    FileExclusion,
    ModConflict,
    ModRequirement,
    PackageRules,
    ResolutionCycle,
)
from .dependencies import reachable
from .inventory import Provider
from .loading import ModLoading, resolve_mod_loading
from .requirements import iter_required_mods


@dataclass(frozen=True)
class ResolutionConflict:
    """All business constraints in one unsatisfiable core, in declaration order."""

    requirements: tuple[ModRequirement, ...] = ()
    duplicates: tuple[DuplicateProviders, ...] = ()
    rules: tuple[ModConflict, ...] = ()
    cycles: tuple[ResolutionCycle, ...] = ()


@dataclass(frozen=True)
class ResolutionLimit:
    """The last candidate failed static validation. Other combinations may work."""

    rounds: int


type ResolutionIssue = ResolutionConflict | ResolutionLimit


@dataclass(frozen=True)
class PackageSelection:
    files: frozenset[str]
    issues: tuple[ResolutionIssue, ...]
    decisions: tuple[int, ...] = ()


def _project(
    solver: Solver, active: dict[int, Constraint], rules: PackageRules
) -> tuple[frozenset[str], tuple[int, ...]]:
    """Test alternatives in request order. A SAT model can include unrelated true variables."""
    decisions: dict[int, None] = {}
    children: defaultdict[int, list[tuple[int, ...]]] = defaultdict(list)
    roots: list[tuple[int, ...]] = []
    for c in active.values():
        if c.kind == 'root':
            roots.append(c.clauses[0])
        elif c.kind == 'required':
            edge = c.clauses[0]
            children[-edge[0]].append(edge[1:])

    def choose(options: tuple[int, ...]) -> int:
        if len(options) == 1:
            return options[0]
        # A previous choice may satisfy this declaration even if it ranks lower.
        for file in options:
            if file in decisions:
                return file
        for file in options:
            if solver.solve(assumptions=[*active, *decisions, file]):
                decisions[file] = None
                return file
        raise AssertionError('No provider for a satisfiable requirement')

    starts = [choose(group) for group in roots]
    traversal: nog.TraversalBreadthFirst[int, None] = nog.TraversalBreadthFirst(
        lambda file, _: (choose(group) for group in children[file])
    )
    selected = set(starts).union(traversal.start_from(start_vertices=starts))
    files = frozenset(rules.files[i - 1] for i in selected)
    return files, tuple(decisions)


def collect_conflict(core: Iterable[Constraint]) -> ResolutionConflict:
    requirements: list[ModRequirement] = []
    duplicates: list[DuplicateProviders] = []
    rules: list[ModConflict] = []
    cycles: list[ResolutionCycle] = []
    for constraint in core:
        match constraint.reason:
            case ModRequirement() as req:
                requirements.append(req)
            case FileExclusion(requests=requests):
                requirements.extend(requests)
            case DuplicateProviders() as pair:
                duplicates.append(pair)
            case ModConflict() as rule:
                rules.append(rule)
            case ResolutionCycle() as cycle:
                cycles.append(cycle)
    return ResolutionConflict(tuple(requirements), tuple(duplicates), tuple(rules), tuple(cycles))


def choose_relaxation(core: Mapping[int, Constraint]) -> list[int]:
    """Keep explicit requests and fixed files whenever possible in the diagnostic preview."""
    priority = (
        'conflict',
        'cycle',
        'invalid',
        'exclude',
        'duplicate',
        'optional',
        'required',
        'root',
        'fixed',
    )
    label = min(core, key=lambda i: (priority.index(core[i].kind), len(core[i].clauses[0])))
    constraint = core[label]
    if constraint.kind in ('exclude', 'duplicate'):
        blocked = {-lit for clause in constraint.clauses for lit in clause}
        edges = [
            i
            for i, c in core.items()
            if c.kind == 'required' and not blocked.isdisjoint(c.clauses[0][1:])
        ]
        if edges:
            return edges
    return [label]


def _solve(
    rules: PackageRules, constraints: list[Constraint], rejected: list[list[int]]
) -> PackageSelection | None:
    last = max((abs(lit) for c in constraints for clause in c.clauses for lit in clause), default=0)
    active = dict(enumerate(constraints, max(last, len(rules.files)) + 1))
    issues: list[ResolutionIssue] = []
    formula = [
        [-label, *clause] for label, constraint in active.items() for clause in constraint.clauses
    ]
    with Solver(name='m22', bootstrap_with=formula) as solver:
        if rejected:
            solver.append_formula(rejected)
        while not solver.solve(assumptions=list(active)):
            if rejected:
                return None  # All remaining combinations failed validation.
            failed = solver.get_core()
            if not failed:
                raise RuntimeError('Expected a labelled conflict from the SAT solver.')
            core = {label: active[label] for label in sorted(failed)}
            issues.append(collect_conflict(core.values()))
            for label in choose_relaxation(core):
                del active[label]
        files, decisions = _project(solver, active, rules)
        return PackageSelection(files, tuple(issues), decisions)


def _cycle(rules: PackageRules, files: AbstractSet[str]) -> Constraint | None:
    """Check mandatory registration order for the selected entries, never for a package as a whole."""
    selected = {
        p.name: p for f in rules.files if f in files for p in rules.graph.mods[f].iter_providers()
    }
    sorter: TopologicalSorter[Provider] = TopologicalSorter()
    for p in selected.values():
        sorter.add(p, *(selected[d.name] for d in iter_required_mods(p.metadata)))
    try:
        sorter.prepare()
    except CycleError as error:
        # CycleError follows predecessor -> successor and repeats the start.
        entries: tuple[Provider, ...] = tuple(reversed(error.args[1][1:]))
        group = tuple(dict.fromkeys(-rules.ids[p.filename] for p in entries))
        return Constraint('cycle', ResolutionCycle(entries), (group,))
    return None


def _replay(rules: PackageRules, enabled: AbstractSet[str]) -> ModLoading:
    return resolve_mod_loading(
        (rules.graph.mods[f] for f in rules.files if f in enabled),
        builtin_versions=rules.versions,
    )


def select_packages(
    rules: PackageRules,
    roots: Sequence[ModRequirement],
    fixed: AbstractSet[str],
    *,
    excluded: Mapping[tuple[str, ...], list[ModRequirement]] = frozendict(),
    conflicts: Iterable[ModConflict] = (),
    include_optional: bool = False,
    max_cycle_rounds: int | None = None,
) -> tuple[PackageSelection, ModLoading]:
    """Retry proven cycles and load-order failures, keeping the first failed replay for diagnosis."""
    if max_cycle_rounds is None:
        max_cycle_rounds = max(32, len(rules.files))
    elif type(max_cycle_rounds) is not int or max_cycle_rounds < 1:
        raise ValueError('max_cycle_rounds must be a positive integer.')
    constraints = list(rules.iter_constraints(roots, fixed, excluded, conflicts, include_optional))
    rejected: list[list[int]] = []
    fallback: tuple[PackageSelection, ModLoading] | None = None
    already_blocked: set[Provider] | None = None
    attempt = 0
    while True:
        attempt += 1
        result = _solve(rules, constraints, rejected)
        if result is None:
            assert fallback is not None
            return fallback
        cut = None if result.issues else _cycle(rules, result.files)
        if cut is not None:
            if attempt < max_cycle_rounds:
                constraints.append(cut)
                continue
            result = PackageSelection(result.files, (ResolutionLimit(attempt),))
        loading = _replay(rules, fixed | result.files)
        if result.issues or not loading.issues or not result.decisions:
            return result, loading
        # An unrelated baseline failure must not start a traversal. Its package
        # can still connect a newly blocked entry to a choice that affects it.
        starts: set[str] = set()
        for issue in loading.issues:
            provider = issue.provider
            if provider.filename not in result.files:
                if already_blocked is None:
                    already_blocked = {i.provider for i in _replay(rules, fixed).issues}
                if provider in already_blocked:
                    continue
            starts.add(provider.filename)
        if not starts:
            return result, loading
        affected = reachable(rules.loading_neighbors, starts)
        block = [-choice for choice in result.decisions if rules.files[choice - 1] in affected]
        if not block:
            return result, loading
        if attempt == max_cycle_rounds:
            return PackageSelection(result.files, (ResolutionLimit(attempt),)), loading
        if fallback is None:
            fallback = result, loading
        rejected.append(block)
