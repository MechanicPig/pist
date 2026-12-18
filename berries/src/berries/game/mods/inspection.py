"""Read a single checked inventory by manifest entry, including disabled candidates."""

from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Literal

from berries.game.everest import DEFAULT_VERSION, Dependency, Version

from .constraints import ModConflict
from .dependencies import reachable, removal_impact
from .diagnostics import BlockedDep, CyclicDep, ModIssue
from .graph import DepGraph
from .inventory import Provider
from .local import is_mod_dependency
from .plans import ModCheck
from .requirements import EffectiveDep, iter_effective_deps, satisfies

type ModScope = Literal['installed', 'enabled', 'loaded']
type DepState = Literal['satisfied', 'assumed', 'missing', 'disabled', 'version', 'blocked']


@dataclass(frozen=True)
class ModuleState:
    """One row per manifest entry. Enabling a file can register only some of its rows."""

    provider: Provider
    enabled: bool
    loaded: bool
    issues: tuple[ModIssue, ...]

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
    dependency: Dependency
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
    declaration: EffectiveDep,
    graph: DepGraph,
    check: ModCheck,
    versions: Mapping[str, Version],
) -> DepStatus:
    state: DepState
    dep, name, optional = declaration.dependency, declaration.name, declaration.optional
    if declaration.builtin:
        version = versions.get(name)
        if version is None:
            state = 'assumed'
        elif declaration.accepts(version):
            state = 'satisfied'
        else:
            state = 'version'
        return DepStatus(source, dep, name, optional, state, (), (), None, version)
    providers = graph.providers(name)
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
    return DepStatus(source, dep, name, optional, state, providers, compatible, selected, None)


class ModView:
    """Reusable declaration and health indexes over one static loading result."""

    def __init__(self, graph: DepGraph, check: ModCheck, versions: Mapping[str, Version]) -> None:
        self.graph = graph
        self.check = check
        direct: defaultdict[Provider, list[ModIssue]] = defaultdict(list)
        self._blocked: dict[Provider, set[Provider]] = {}
        for issue in check.issues:
            direct[issue.source].append(issue)
            if isinstance(issue, (BlockedDep, CyclicDep)):
                self._blocked.setdefault(issue.source, set()).update(
                    p
                    for p in issue.providers
                    if p.filename in check.selection.enabled_set
                    and satisfies(p.metadata, issue.dependency)
                )
        states: dict[Provider, ModuleState] = {}
        dependencies: dict[Provider, tuple[DepStatus, ...]] = {}
        reverse: defaultdict[Provider, list[DepStatus]] = defaultdict(list)
        for mod in graph.mods.values():
            for provider in mod.iter_providers():
                states[provider] = ModuleState(
                    provider,
                    provider.filename in check.selection.enabled_set,
                    check.loading.providers.get(provider.name) == provider,
                    tuple(direct.get(provider, ())),
                )
                metadata = provider.metadata
                entries = tuple(
                    _status(provider, dep, graph, check, versions)
                    for dep in iter_effective_deps(metadata)
                )
                dependencies[provider] = entries
                for entry in entries:
                    for candidate in entry.compatible:
                        reverse[candidate].append(entry)
        self._states = states
        self._dependencies = dependencies
        self._reverse = reverse
        self.modules = tuple(states.values())

    @cached_property
    def duplicates(self) -> Mapping[str, tuple[Provider, ...]]:
        return frozendict(
            (n, ps)  # pyright: ignore[reportCallIssue]
            for n, ps in self.graph.by_name.items()
            if len(ps) > 1
        )

    @cached_property
    def missing(self) -> Mapping[str, tuple[DepStatus, ...]]:
        return self.gaps(missing_only=True)

    @property
    def issues(self) -> tuple[ModIssue, ...]:
        return self.check.issues

    def providers(self, name: str) -> tuple[Provider, ...]:
        return self.graph.providers(name)

    def __getitem__(self, provider: Provider) -> ModuleState:
        return self._states[provider]

    def dependencies(self, provider: Provider) -> tuple[DepStatus, ...]:
        """Direct declarations, including optional and engine requirements."""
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

    def issues_for(self, provider: Provider, *, recursive: bool = False) -> tuple[ModIssue, ...]:
        """Follow blocked requirements to their causes, preserving check order."""
        if not recursive or provider not in self._blocked:
            return self[provider].issues
        sources = reachable(self._blocked, [provider])
        return tuple(i for i in self.issues if i.source in sources)

    def gaps(
        self,
        *,
        scope: ModScope = 'installed',
        include_optional: bool = False,
        missing_only: bool = False,
    ) -> Mapping[str, tuple[DepStatus, ...]]:
        """Group unavailable local requirements. Disabled but compatible files need no download."""
        groups: defaultdict[str, list[DepStatus]] = defaultdict(list)
        for p, entries in self._dependencies.items():
            if not self._in_scope(p, scope):
                continue
            for d in entries:
                if (d.optional and not include_optional) or not is_mod_dependency(d.name):
                    continue
                if not d.providers or (not missing_only and not d.compatible):
                    groups[d.name].append(d)
        return frozendict(
            (name, tuple(items))  # pyright: ignore[reportCallIssue]
            for name, items in groups.items()
        )

    def conflicts(self, rules: Iterable[ModConflict]) -> list[ModConflict]:
        """Match rules for display without changing loading diagnoses or selecting an action."""
        return [
            rule for rule in rules if rule.matches(self.graph, self.check.selection.enabled_set)
        ]

    def orphans(
        self, removing: Iterable[str], *, scope: Literal['installed', 'enabled'] = 'installed'
    ) -> Mapping[str, tuple[DepStatus, ...]]:
        """Preview orphan files and their original incoming requirements after removing filenames."""
        targets = {removing} if isinstance(removing, str) else set(removing)
        if unknown := targets - self.graph.mods.keys():
            raise ValueError(f'Unknown Mod files: {sorted(unknown)}')
        files = self.graph.mods.keys() if scope == 'installed' else self.check.selection.enabled_set
        impact = removal_impact(self.graph, targets & files, files)
        return frozendict(
            (  # pyright: ignore[reportCallIssue]
                name,
                tuple(
                    dep
                    for provider in self.graph.mods[name].iter_providers()
                    for dep in self._iter_dependents(provider, scope=scope)
                ),
            )
            for name in impact.orphaned
        )
