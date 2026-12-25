"""User-defined conflicts evaluated against installed providers."""

lazy from collections.abc import Iterator, Set as AbstractSet

from berries.game.mods.manifest import ModuleSpec

from .requirements import satisfies
lazy from .graph import DepGraph


class ModConflictRule:
    """Match when every member has a suitable enabled provider, in any order."""

    def __init__(self, *members: str | ModuleSpec) -> None:
        if not all(isinstance(item, (str, ModuleSpec)) for item in members):
            raise TypeError('Conflict members must be module names or ModuleSpec instances.')
        self._members = frozenset(members)
        if len(self._members) < 2:
            raise ValueError('A conflict needs at least two distinct members.')

    @property
    def members(self) -> frozenset[str | ModuleSpec]:
        """The distinct conditions that must all match."""
        return self._members

    def __repr__(self) -> str:
        return f'{type(self).__name__}({", ".join(sorted(map(repr, self._members)))})'

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ModConflictRule):
            return NotImplemented
        return self._members == other._members

    def __hash__(self) -> int:
        return hash(self._members)

    def iter_groups(self, graph: DepGraph) -> Iterator[list[str]]:
        """Yield one provider group per member, in no particular group order."""
        for item in self._members:
            if isinstance(item, ModuleSpec):
                yield [
                    p.filename for p in graph.providers(item.name) if satisfies(p.metadata, item)
                ]
            else:
                yield [p.filename for p in graph.providers(item)]

    def matches(self, graph: DepGraph, enabled: AbstractSet[str]) -> bool:
        return all(not enabled.isdisjoint(group) for group in self.iter_groups(graph))
