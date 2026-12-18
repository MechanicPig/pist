"""Required dependency relations between physical packages."""

from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

import nographs as nog

from .graph import DepGraph
from .requirements import iter_required_mods, satisfies


@dataclass(frozen=True)
class DepImpact:
    """Required consumers and orphan candidates within a specific package scope."""

    affected: tuple[str, ...]
    orphaned: tuple[str, ...]


def reachable[T](graph: Mapping[T, AbstractSet[T]], roots: Iterable[T]) -> set[T]:
    starts = set(roots)
    traversal: nog.TraversalBreadthFirst[T, None] = nog.TraversalBreadthFirst(
        lambda node, _: graph.get(node, ())
    )
    return starts.union(traversal.start_from(start_vertices=starts))


def removal_impact(
    graph: DepGraph,
    targets: AbstractSet[str],
    scope: AbstractSet[str],
    *,
    dependents: bool = False,
) -> DepImpact:
    """Return affected consumers and now unshared dependencies within scope."""
    dependencies: dict[str, set[str]] = {}
    requirements: list[tuple[str, set[str]]] = []
    for filename, mod in graph.mods.items():
        if filename not in scope:
            continue
        for metadata in mod.manifest:
            for dep in iter_required_mods(metadata):
                options = {
                    p.filename
                    for p in graph.providers(dep.name)
                    if p.filename in scope and satisfies(p.metadata, dep)
                }
                if options:
                    requirements.append((filename, options))
                # Never recommend a particular duplicate for removal.
                if len(options) == 1:
                    dependencies.setdefault(filename, set()).update(options)

    lost = set(targets)
    while affected := {f for f, options in requirements if f not in lost and options <= lost}:
        lost.update(affected)

    removed = lost if dependents else targets
    candidates = reachable(dependencies, removed) - removed
    # Protect every candidate still reachable from another package. Cut edges
    # through the explicitly removed targets, and protect all alternatives.
    retained: dict[str, set[str]] = {}
    for filename, options in requirements:
        if filename not in removed:
            retained.setdefault(filename, set()).update(options - removed)
    protected = reachable(retained, scope - removed - candidates)
    return DepImpact(
        affected=tuple(f for f in graph.mods if f in lost and f not in targets),
        orphaned=tuple(f for f in graph.mods if f in candidates and f not in protected),
    )
