"""Translate the installed manifests into constraints over physical file switches."""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from functools import cached_property
from itertools import combinations
from typing import Literal

from berries.game.everest import DEFAULT_VERSION, Dependency, Version

from .graph import DepGraph
from .inventory import Provider
from .requirements import BUILTINS, iter_effective_deps, satisfies


@dataclass(frozen=True)
class ModRequirement:
    """File pins have no module name. A named exclusion records each matched file."""

    name: str | None = None
    dependency: Dependency | None = None
    filename: str | None = None
    optional: bool = False
    source: Provider | None = None
    excluded: bool = False
    fixed: bool = False


@dataclass(frozen=True)
class ModConflict:
    """All members present together. Strings are exact names or explicit file: selectors."""

    members: tuple[str | Dependency, ...]
    message: str

    def __post_init__(self) -> None:
        if len(self.members) < 2 or isinstance(self.members, str):
            raise ValueError('A conflict needs at least two members.')

    def iter_groups(self, graph: DepGraph) -> Iterator[tuple[str, ...]]:
        """Each member matches any one of its provider files."""
        for item in self.members:
            if isinstance(item, Dependency):
                yield tuple(
                    p.filename for p in graph.providers(item.name) if satisfies(p.metadata, item)
                )
            elif item.startswith('file:'):
                file = item.removeprefix('file:')
                yield (file,) if file in graph.mods else ()
            else:
                yield tuple(p.filename for p in graph.providers(item.removeprefix('name:')))

    def matches(self, graph: DepGraph, enabled: AbstractSet[str]) -> bool:
        return all(not enabled.isdisjoint(group) for group in self.iter_groups(graph))


@dataclass(frozen=True)
class ResolutionCycle:
    """Providers in required-dependency order. The last depends on the first."""

    providers: tuple[Provider, ...]


@dataclass(frozen=True)
class DuplicateProviders:
    """Two specific manifest entries that cannot register the same module together."""

    left: Provider
    right: Provider

    @property
    def name(self) -> str:
        return self.left.name


@dataclass(frozen=True)
class FileExclusion:
    """All selectors imposing the same physical exclusion."""

    requests: tuple[ModRequirement, ...]


type Clause = tuple[int, ...]


@dataclass(frozen=True)
class Constraint:
    """One business constraint, guarded by a single SAT assumption."""

    kind: Literal[
        'root',
        'required',
        'optional',
        'duplicate',
        'invalid',
        'exclude',
        'conflict',
        'cycle',
        'fixed',
    ]
    reason: ModRequirement | ModConflict | ResolutionCycle | FileExclusion | DuplicateProviders
    clauses: tuple[Clause, ...]


class PackageRules:
    """Immutable for one graph and engine configuration. No solver sessions are retained."""

    def __init__(self, graph: DepGraph, versions: Mapping[str, Version]) -> None:
        self.graph = graph
        self.versions = versions
        self.ids = {file: i for i, file in enumerate(graph.mods, 1)}
        self.files = tuple(graph.mods)
        self.providers = {
            name: sorted(
                group, key=lambda p: (p.metadata.version or DEFAULT_VERSION).numbers, reverse=True
            )
            for name, group in graph.by_name.items()
        }

    @cached_property
    def loading_neighbors(self) -> Mapping[str, AbstractSet[str]]:
        """Undirected links across all alternatives, including unselected siblings."""
        neighbors: defaultdict[str, set[str]] = defaultdict(set)

        def connect(file: str, name: str) -> None:
            providers = self.graph.providers(name)
            if not providers:
                return
            # One representative connects all providers and consumers without
            # materializing every provider-consumer pair for a popular module.
            other = providers[0].filename
            if file != other:
                neighbors[file].add(other)
                neighbors[other].add(file)

        for file, mod in self.graph.mods.items():
            for metadata in mod.manifest:
                connect(file, metadata.name)
                for dep in iter_effective_deps(metadata):
                    # Only unsatisfied engine declarations can cause a delayed
                    # lookup by the original name (notably EverestCore).
                    if dep.builtin:
                        version = self.versions.get(dep.name)
                        if version is None or dep.accepts(version):
                            continue
                    connect(file, dep.presence_name)
        return neighbors

    def _candidates(self, req: ModRequirement) -> Clause:
        if req.filename is not None:
            return (self.ids[req.filename],)
        assert req.name is not None
        return tuple(
            self.ids[p.filename]
            for p in self.providers.get(req.name, ())
            if req.dependency is None or satisfies(p.metadata, req.dependency)
        )

    @cached_property
    def _base(self) -> tuple[Constraint, ...]:
        return tuple(self._iter_manifest_constraints({}, False))

    def _iter_manifest_constraints(
        self, held: Mapping[int, int], include_optional: bool
    ) -> Iterator[Constraint]:
        def incompatible(left: int, right: int) -> Clause:
            # Two already enabled files alone must not invalidate a new request.
            if left in held and right in held:
                return (-left, -right)
            return (-held.get(left, left), -held.get(right, right))

        for group in self.providers.values():
            for left, right in combinations(group, 2):
                pair = incompatible(self.ids[left.filename], self.ids[right.filename])
                yield Constraint('duplicate', DuplicateProviders(left, right), (pair,))

        expanded: list[Constraint] = []
        for file, mod in self.graph.mods.items():
            src = self.ids[file]
            for p in mod.iter_providers():
                if p.name in BUILTINS:
                    yield Constraint('invalid', ModRequirement(p.name, source=p), ((-src,),))
                for dep in iter_effective_deps(p.metadata):
                    req = ModRequirement(dep.name, dep.dependency, source=p, optional=dep.optional)
                    if dep.builtin:
                        # An optional alias can be absent at the time of registration.
                        if dep.optional and dep.presence_name not in BUILTINS:
                            continue
                        version = self.versions.get(dep.name)
                        if version is not None and not dep.accepts(version):
                            yield Constraint('invalid', req, ((-src,),))
                        continue

                    choices: list[int] = []
                    exclusions: list[Clause] = []
                    for q in self.providers.get(dep.name, ()):
                        candidate = self.ids[q.filename]
                        if satisfies(q.metadata, dep.dependency):
                            choices.append(candidate)
                        elif dep.optional:
                            exclusions.append(incompatible(src, candidate))
                        elif src in held:
                            exclusions.append((-held[src], -candidate))

                    # The first clause of a required constraint supplies the projection edge.
                    if not dep.optional or (include_optional and choices):
                        edge = (-src,) + tuple(choices)
                        constraint = Constraint('required', req, (edge,) + tuple(exclusions))
                        if dep.optional:
                            expanded.append(constraint)
                        else:
                            yield constraint
                    elif exclusions:
                        yield Constraint('optional', req, tuple(exclusions))
        # Preserve mandatory-before-optional preference when projecting a solution.
        yield from expanded

    def iter_constraints(
        self,
        roots: Iterable[ModRequirement],
        fixed: AbstractSet[str],
        excluded: Mapping[tuple[str, ...], list[ModRequirement]],
        conflicts: Iterable[ModConflict],
        include_optional: bool,
    ) -> Iterator[Constraint]:
        for req in roots:
            yield Constraint('root', req, (self._candidates(req),))
        for files, requests in excluded.items():
            clauses = tuple((-self.ids[f],) for f in files)
            yield Constraint('exclude', FileExclusion(tuple(requests)), clauses)

        # Being enabled before the request constrains alternatives without
        # pulling unrelated dependencies into the requested closure.
        variable = len(self.ids)
        held: dict[int, int] = {}
        for f in self.files:
            if f in fixed:
                variable += 1
                held[self.ids[f]] = variable
                yield Constraint('fixed', ModRequirement(filename=f, fixed=True), ((variable,),))

        if held or include_optional:
            yield from self._iter_manifest_constraints(held, include_optional)
        else:
            yield from self._base

        for rule in conflicts:
            groups = list(rule.iter_groups(self.graph))
            if not all(groups):
                continue
            encoding: list[Clause] = []
            block = []
            for files in groups:
                if not fixed.isdisjoint(files):
                    continue
                variable += 1
                block.append(-variable)
                encoding.extend((-self.ids[f], variable) for f in files)
            encoding.append(tuple(block))
            yield Constraint('conflict', rule, tuple(encoding))
