"""Read a single checked inventory by manifest entry, including disabled candidates."""

from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
lazy from collections.abc import Iterable, Iterator
lazy from typing import Literal

import nographs as nog

from berries.game.mods import dependencies as deps
from berries.game.mods.dependencies.graph import reachable
from berries.game.mods.dependencies.requirements import iter_unique_deps, satisfies
from berries.game.mods.manifest import DEFAULT_VERSION
lazy from berries.game.mods.inventory import Provider
lazy from berries.game.mods.manifest import ModuleSpec
lazy from berries.game.version import Version

lazy from .plans import ModCheck

type ModScope = Literal['installed', 'enabled', 'loaded']
type DepState = Literal['satisfied', 'assumed', 'missing', 'disabled', 'version', 'blocked']
type _DepTraversal = nog.TraversalDepthFirstFlex[deps.DirectDepIssue | deps.BlockedDep, int, None]


@dataclass(frozen=True)
class ModuleState:
    """One row per manifest entry. Enabling a file can register only some of its rows."""

    provider: Provider
    enabled: bool
    loaded: bool
    issues: tuple[deps.ModIssue, ...]

    @property
    def name(self) -> str:
        return self.provider.name

    @property
    def filename(self) -> str:
        return self.provider.filename


@dataclass(frozen=True)
class DepStatus:
    """One declared requirement, with its original spelling and actual binding."""

    source: Provider
    spec: ModuleSpec
    name: str
    optional: bool
    state: DepState
    providers: tuple[Provider, ...]
    compatible: tuple[Provider, ...]
    selected: Provider | None
    builtin_version: Version | None

    @property
    def current_version(self) -> Version | None:
        if self.selected is not None:
            return self.selected.metadata.version or DEFAULT_VERSION
        return self.builtin_version


def _status(
    source: Provider,
    dep: deps.Dependency,
    check: ModCheck,
) -> DepStatus:
    state: DepState
    name = dep.name
    if dep.is_builtin:
        version = check.builtin_versions.version_for(name)
        if version is None:
            state = 'assumed'
        elif dep.accepts(version):
            state = 'satisfied'
        else:
            state = 'version'
        return DepStatus(source, dep.spec, name, dep.optional, state, (), (), None, version)
    providers = check.graph.providers(name)
    compatible = tuple(p for p in providers if satisfies(p.metadata, dep))
    selected = check.loading.providers.get(name)
    if selected is not None:
        state = 'satisfied' if selected in compatible else 'version'
    elif not providers:
        state = 'missing'
    elif not compatible:
        state = 'version'
    elif any(p.filename in check.selection.enabled_set for p in compatible):
        state = 'blocked'
    else:
        state = 'disabled'
    return DepStatus(
        source, dep.spec, name, dep.optional, state, providers, compatible, selected, None
    )


class ModView:
    """Reusable declaration and health indexes over one static loading result."""

    def __init__(self, check: ModCheck) -> None:
        self.check = check
        direct: defaultdict[Provider, list[deps.ModIssue]] = defaultdict(list)
        self._blocked: dict[Provider, set[Provider]] = {}
        for issue in check.issues:
            direct[issue.source].append(issue)
            if isinstance(issue, (deps.BlockedDep, deps.CyclicDep)):
                self._blocked.setdefault(issue.source, set()).update(issue.blockers)
        states: dict[Provider, ModuleState] = {}
        dependencies: dict[Provider, tuple[DepStatus, ...]] = {}
        reverse: defaultdict[Provider, list[DepStatus]] = defaultdict(list)
        for mod in self.graph.mods.values():
            for provider in mod.iter_providers():
                states[provider] = ModuleState(
                    provider,
                    provider.filename in check.selection.enabled_set,
                    check.loading.providers.get(provider.name) == provider,
                    tuple(direct.get(provider, ())),
                )
                metadata = provider.metadata
                entries = tuple(_status(provider, dep, check) for dep in iter_unique_deps(metadata))
                dependencies[provider] = entries
                for entry in entries:
                    for candidate in entry.compatible:
                        reverse[candidate].append(entry)
        self._states = states
        self._dependencies = dependencies
        self._reverse = reverse
        self.modules = tuple(states.values())

    @property
    def graph(self) -> deps.DepGraph:
        return self.check.graph

    @cached_property
    def duplicates(self) -> frozendict[str, tuple[Provider, ...]]:
        return self.graph.duplicates

    @cached_property
    def missing(self) -> frozendict[str, tuple[DepStatus, ...]]:
        return frozendict(
            (name, tuple(items))  # pyright: ignore[reportCallIssue]
            for name, items in self.gaps(missing_only=True).items()
        )

    @property
    def issues(self) -> tuple[deps.ModIssue, ...]:
        return self.check.issues

    def providers(self, name: str) -> tuple[Provider, ...]:
        return self.graph.providers(name)

    def __getitem__(self, provider: Provider) -> ModuleState:
        return self._states[provider]

    def dependencies(self, provider: Provider) -> tuple[DepStatus, ...]:
        """Distinct direct requirements, including optional and engine dependencies."""
        return self._dependencies[provider]

    def _in_scope(self, p: Provider, scope: ModScope) -> bool:
        match scope:
            case 'installed':
                return True
            case 'enabled':
                return self[p].enabled
            case 'loaded':
                return self[p].loaded
            case _:
                raise ValueError(f'Unknown Mod scope: {scope}')

    def dependents(
        self, provider: Provider, *, scope: ModScope = 'installed', include_optional: bool = False
    ) -> list[DepStatus]:
        """Compatible declarations. Loaded scope requires an actual binding on both ends."""
        return list(self._iter_dependents(provider, scope=scope, include_optional=include_optional))

    def _iter_dependents(
        self, provider: Provider, *, scope: ModScope, include_optional: bool = False
    ) -> Iterator[DepStatus]:
        for dep in self._reverse.get(provider, ()):
            if not include_optional and dep.optional:
                continue
            if scope == 'loaded' and dep.selected != provider:
                continue
            if self._in_scope(dep.source, scope):
                yield dep

    def roots(self, *, scope: ModScope = 'installed') -> list[Provider]:
        """Modules without a required consumer in this scope. Cycles may have no root."""
        return [
            p
            for p in self._states
            if self._in_scope(p, scope) and not any(self._iter_dependents(p, scope=scope))
        ]

    def issues_for(self, provider: Provider, *, recursive: bool = False) -> list[deps.ModIssue]:
        """Follow blocked requirements to their causes, preserving check order."""
        if not recursive or provider not in self._blocked:
            return list(self[provider].issues)
        sources = reachable(self._blocked, [provider])
        return [i for i in self.issues if i.source in sources]

    def _iter_downstream(
        self, issue: deps.DepIssue
    ) -> Iterator[deps.DirectDepIssue | deps.BlockedDep]:
        if isinstance(issue, deps.BlockedDep):
            # DFS pushes successors onto a stack. Preserve scan and declaration order.
            for provider in reversed(issue.blockers):
                for child in reversed(self[provider].issues):
                    if isinstance(child, deps.DepIssue):
                        yield child

    def _trace(
        self, issue: deps.DirectDepIssue | deps.BlockedDep, mode: nog.DFSMode
    ) -> _DepTraversal:
        # Shared paths meet at the same issue object. Equal declarations in a
        # manifest are still separate occurrences and must not collapse.
        traversal: _DepTraversal = nog.TraversalDepthFirstFlex(
            id, nog.GearDefault(), lambda item, _: self._iter_downstream(item)
        )
        return traversal.start_from(
            issue,
            mode=mode,
            report=nog.DFSEvent.ENTERING,
            compute_trace=mode == nog.DFSMode.ALL_PATHS,
        )

    def iter_root_causes(
        self, issue: deps.DirectDepIssue | deps.BlockedDep
    ) -> Iterator[deps.DirectDepIssue]:
        """Yield each reachable direct failure once, stopping at cycle diagnostics."""
        for item in self._trace(issue, nog.DFSMode.DFS_TREE):
            if not isinstance(item, deps.BlockedDep):
                yield item

    def iter_dep_chains(
        self, issue: deps.DirectDepIssue | deps.BlockedDep
    ) -> Iterator[deps.DepChain]:
        """Yield every path to a direct failure, including paths to shared causes."""
        traversal = self._trace(issue, nog.DFSMode.ALL_PATHS)
        for item in traversal:
            if not isinstance(item, deps.BlockedDep):
                yield deps.DepChain(tuple(step.source for step in traversal.trace), item)

    def gaps(
        self,
        *,
        scope: ModScope = 'installed',
        include_optional: bool = False,
        missing_only: bool = False,
    ) -> dict[str, list[DepStatus]]:
        """Group unavailable local requirements. Disabled but compatible files need no download."""
        groups: dict[str, list[DepStatus]] = {}
        for p, entries in self._dependencies.items():
            if not self._in_scope(p, scope):
                continue
            for d in entries:
                if (d.optional and not include_optional) or not deps.is_mod_dependency(d.name):
                    continue
                if not d.providers or (not missing_only and not d.compatible):
                    groups.setdefault(d.name, []).append(d)
        return groups

    def conflicts(self, rules: Iterable[deps.ModConflictRule]) -> list[deps.ModConflictRule]:
        """Match rules for display without changing loading diagnoses or selecting an action."""
        return [
            rule for rule in rules if rule.matches(self.graph, self.check.selection.enabled_set)
        ]

    def orphans(
        self, removing: str | Iterable[str], *, enable_only: bool = False
    ) -> dict[str, list[DepStatus]]:
        """Preview orphans and their consumers among all installed files or only enabled ones."""
        targets = {removing} if isinstance(removing, str) else set(removing)
        if unknown := targets - self.graph.mods.keys():
            raise ValueError(f'Unknown Mod files: {sorted(unknown)}')
        files = self.check.selection.enabled_set if enable_only else self.graph.mods.keys()
        impact = deps.removal_impact(self.graph, targets & files, files)
        return self.orphan_reasons(impact)

    def orphan_reasons(self, impact: deps.DepImpact) -> dict[str, list[DepStatus]]:
        """Look up an existing impact's requirements in the pre-change view."""
        reasons: dict[str, list[DepStatus]] = {}
        for name, consumers in impact.orphan_consumers.items():
            sources = set(consumers)
            if name not in self.graph.mods or not sources <= self.graph.mods.keys():
                raise ValueError('Orphan reasons require the inventory before removal.')
            reasons[name] = [
                dep
                for provider in self.graph.mods[name].iter_providers()
                for dep in self._iter_dependents(provider, scope='installed')
                if dep.source.filename in sources
            ]
        return reasons
