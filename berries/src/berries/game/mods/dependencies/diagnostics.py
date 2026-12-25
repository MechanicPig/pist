"""Explain the difference between installed, selected and loadable mods."""

from dataclasses import dataclass
lazy from collections.abc import Mapping, Sequence, Set as AbstractSet
lazy from typing import ClassVar, Literal

import nographs as nog

lazy from berries.game.mods.inventory import Provider
lazy from berries.game.mods.manifest import ModuleSpec
lazy from berries.game.version import Version

from .requirements import satisfies
lazy from .loading import ModLoading
lazy from .requirements import BuiltinVersions


@dataclass(frozen=True)
class _Issue:
    source: Provider
    providers: tuple[Provider, ...]

    @property
    def filename(self) -> str:
        return self.source.filename

    @property
    def name(self) -> str:
        return self.source.name


@dataclass(frozen=True)
class DuplicateName(_Issue):
    kind: ClassVar[Literal['duplicate']] = 'duplicate'
    selected: Provider | None
    builtin_version: Version | None


@dataclass(frozen=True)
class DepIssue(_Issue):
    spec: ModuleSpec
    optional: bool


class MissingDep(DepIssue):
    kind: ClassVar[Literal['missing']] = 'missing'


class DisabledDep(DepIssue):
    kind: ClassVar[Literal['disabled']] = 'disabled'


@dataclass(frozen=True)
class IncompatibleDep(DepIssue):
    kind: ClassVar[Literal['version']] = 'version'
    selected: Provider | None
    builtin_version: Version | None


@dataclass(frozen=True)
class CyclicDep(DepIssue):
    kind: ClassVar[Literal['cycle']] = 'cycle'
    blockers: tuple[Provider, ...]


@dataclass(frozen=True)
class BlockedDep(DepIssue):
    """Enabled compatible providers whose own dependencies prevented loading."""

    kind: ClassVar[Literal['blocked']] = 'blocked'
    blockers: tuple[Provider, ...]


type DirectDepIssue = MissingDep | DisabledDep | IncompatibleDep | CyclicDep
type ModIssue = DuplicateName | DirectDepIssue | BlockedDep


@dataclass(frozen=True)
class DepChain:
    """A path from the queried declaration's owner to the direct cause's owner."""

    path: tuple[Provider, ...]
    cause: DirectDepIssue


def _strong_components(blocked: Mapping[Provider, AbstractSet[Provider]]) -> dict[Provider, int]:
    """Use Tarjan's algorithm to label each component with its root's DFS index.

    Adapted from the NoGraphs example for non-recursive Tarjan traversal.
    https://nographs.readthedocs.io/en/latest/reduction_of_other_problems.html#strongly-connected-components
    """
    if not blocked:
        return {}
    dfs = nog.TraversalDepthFirst(lambda p, _: blocked.get(p, ()))
    dfs.start_from(
        start_vertices=blocked,
        compute_index=True,
        compute_trace=True,
        report=nog.DFSEvent.IN_OUT | nog.DFSEvent.SOME_NON_TREE_EDGE,
    )
    # Insertion order doubles as the stack of entries not yet assigned a component.
    low: dict[Provider, int] = {}
    components: dict[Provider, int] = {}
    for node in dfs:
        if dfs.event in nog.DFSEvent.ENTERING:
            low[node] = dfs.index[node]
            continue
        if dfs.event == nog.DFSEvent.SOME_NON_TREE_EDGE:
            if node not in low:
                continue
            link = dfs.index[node]
        elif (link := low[node]) == dfs.index[node]:
            while True:
                member, _ = low.popitem()
                components[member] = link
                if member == node:
                    break
            continue

        # A non-tree edge contributes its target's index, a returning child its low-link.
        parent = dfs.trace[-2]
        low[parent] = min(low[parent], link)
    return components


def diagnose(
    loading: ModLoading,
    providers: Mapping[str, Sequence[Provider]],
    enabled: AbstractSet[str],
    builtin_versions: BuiltinVersions,
) -> list[ModIssue]:
    issues: list[ModIssue] = []
    for skipped in loading.duplicates:
        issues.append(
            DuplicateName(
                skipped,
                tuple(providers[skipped.name]),
                loading.providers.get(skipped.name),
                builtin_versions.version_for(skipped.name),
            )
        )

    # A name can identify several delayed entries with different requirements.
    # Follow only edges that could actually satisfy this specific declaration.
    blocked: dict[Provider, set[Provider]] = {}
    for issue in loading.issues:
        for failure in issue.required:
            if failure.loaded is None:
                spec = failure.spec
                blocked.setdefault(issue.provider, set()).update(
                    p
                    for p in providers.get(spec.name, ())
                    if p.filename in enabled and satisfies(p.metadata, spec)
                )
    components = _strong_components(blocked)
    for issue in loading.issues:
        source = issue.provider
        for optional, failures in ((False, issue.required), (True, issue.optional)):
            for failure in failures:
                spec = failure.spec
                builtin = (
                    None
                    if failure.loaded is None
                    else builtin_versions.version_for(failure.loaded.name)
                )
                available = () if builtin is not None else tuple(providers.get(spec.name, ()))
                compatible = [p for p in available if satisfies(p.metadata, spec)]
                active = tuple(p for p in compatible if p.filename in enabled)
                if failure.loaded is not None or (available and not compatible):
                    issues.append(
                        IncompatibleDep(
                            source,
                            available,
                            spec,
                            optional,
                            loading.providers.get(spec.name) if builtin is None else None,
                            builtin,
                        )
                    )
                elif not available:
                    issues.append(MissingDep(source, available, spec, optional))
                elif not active:
                    issues.append(DisabledDep(source, available, spec, optional))
                elif any(components[source] == components[p] for p in active):
                    issues.append(CyclicDep(source, available, spec, optional, active))
                else:
                    issues.append(BlockedDep(source, available, spec, optional, active))
    return issues
