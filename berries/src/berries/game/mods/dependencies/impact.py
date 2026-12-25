"""Required dependency relations between mods."""

from dataclasses import dataclass
lazy from collections.abc import Set as AbstractSet

from .graph import reachable
from .requirements import iter_required_modules, satisfies
lazy from .graph import DepGraph


@dataclass(frozen=True)
class DepImpact:
    """Affected mods and the original consumers of each orphan, in scan order."""

    affected: tuple[str, ...]
    orphan_consumers: frozendict[str, tuple[str, ...]]

    @property
    def orphaned(self) -> tuple[str, ...]:
        return tuple(self.orphan_consumers)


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
            for spec in iter_required_modules(metadata):
                options = {
                    p.filename
                    for p in graph.providers(spec.name)
                    if p.filename in scope and satisfies(p.metadata, spec)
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
    # Protect every candidate still reachable from another mod. Cut edges
    # through the explicitly removed targets, and protect all alternatives.
    retained: dict[str, set[str]] = {}
    consumers: dict[str, dict[str, None]] = {f: {} for f in graph.mods if f in candidates}
    for filename, options in requirements:
        if filename not in removed:
            retained.setdefault(filename, set()).update(options - removed)
        for candidate in options:
            if candidate in consumers:
                consumers[candidate][filename] = None
    protected = reachable(retained, scope - removed - candidates)
    return DepImpact(
        affected=tuple(f for f in graph.mods if f in lost and f not in targets),
        orphan_consumers=frozendict(
            (name, tuple(files))  # pyright: ignore[reportCallIssue]
            for name, files in consumers.items()
            if name not in protected
        ),
    )
