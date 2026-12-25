"""Distinct manifest requirements across the entire installation, in scan order."""

from dataclasses import dataclass
from itertools import chain
lazy from collections.abc import Iterable, Iterator, Mapping, Sequence, Set as AbstractSet
lazy from typing import Self

import nographs as nog

from berries.game.mods.inventory import ModInfo
lazy from berries.game.mods.inventory import Provider
lazy from berries.game.mods.manifest import ModuleMeta, ModuleSpec


@dataclass(frozen=True)
class DepDecl:
    """A distinct requirement within one manifest entry, including its optionality."""

    provider: Provider
    spec: ModuleSpec
    optional: bool

    @property
    def metadata(self) -> ModuleMeta:
        return self.provider.metadata


class DepGraph:
    """Read-only declaration indexes built in input order or reused from an existing graph."""

    def __new__(cls, mods: Iterable[ModInfo] | DepGraph = ()) -> Self:
        if isinstance(mods, DepGraph):
            if isinstance(mods, cls):
                return mods
            mods = mods.mods.values()
        graph = super().__new__(cls)
        graph._init(mods)
        return graph

    def _init(self, mods: Iterable[ModInfo]) -> None:
        mods_by_file: dict[str, ModInfo] = {}
        providers: dict[str, list[Provider]] = {}
        self._by_file: dict[str, list[DepDecl]] = {}
        self._forward: dict[str, list[DepDecl]] = {}
        self._reverse: dict[str, list[DepDecl]] = {}
        for mod in mods:
            if mod.filename in mods_by_file:
                raise ValueError(f'Duplicate physical filename: {mod.filename}')
            mods_by_file[mod.filename] = mod
            declarations: list[DepDecl] = []
            self._by_file[mod.filename] = declarations
            for provider in mod.iter_providers():
                metadata = provider.metadata
                providers.setdefault(metadata.name, []).append(provider)
                for optional, specs in (
                    (False, metadata.dependencies),
                    (True, metadata.optional_dependencies),
                ):
                    for spec in specs:
                        item = DepDecl(provider, spec, optional)
                        declarations.append(item)
                        self._forward.setdefault(metadata.name, []).append(item)
                        self._reverse.setdefault(spec.name, []).append(item)
        self._mods = frozendict(mods_by_file)  # pyright: ignore[reportCallIssue]
        self._by_name = frozendict(
            (name, tuple(items))  # pyright: ignore[reportCallIssue]
            for name, items in providers.items()
        )

    @property
    def mods(self) -> frozendict[str, ModInfo]:
        return self._mods

    @property
    def by_name(self) -> frozendict[str, tuple[Provider, ...]]:
        return self._by_name

    @property
    def duplicates(self) -> frozendict[str, tuple[Provider, ...]]:
        """Group names with multiple providers, regardless of activation or load order."""
        return frozendict(
            (name, providers)  # pyright: ignore[reportCallIssue]
            for name, providers in self.by_name.items()
            if len(providers) > 1
        )

    def providers(self, name: str) -> tuple[Provider, ...]:
        """Return all candidates for an exact module name, including disabled mods."""
        return self.by_name.get(name, ())

    def _direct_dependencies(self, mod: ModInfo | str) -> Sequence[DepDecl]:
        if isinstance(mod, str):
            return self._forward.get(mod, ())
        if self.mods.get(mod.filename) is not mod:
            raise ValueError(f'Mod does not belong to this dependency graph: {mod.filename}')
        return self._by_file[mod.filename]

    def iter_dependencies(
        self,
        mod: ModInfo | str | Iterable[ModInfo | str],
        *,
        recursive: bool = False,
        include_optional: bool = False,
    ) -> Iterator[DepDecl]:
        """Walk the requested mods or module names, yielding each distinct declaration once."""
        roots = (mod,) if isinstance(mod, (str, ModInfo)) else mod
        return self._iter_declarations(
            chain.from_iterable(self._direct_dependencies(root) for root in roots),
            reverse=False,
            recursive=recursive,
            include_optional=include_optional,
        )

    def iter_dependents(
        self, name: str | Iterable[str], *, recursive: bool = False, include_optional: bool = False
    ) -> Iterator[DepDecl]:
        """Look up declarations even when no installed module provides a requested name."""
        names = (name,) if isinstance(name, str) else name
        return self._iter_declarations(
            chain.from_iterable(self._reverse.get(root, ()) for root in names),
            reverse=True,
            recursive=recursive,
            include_optional=include_optional,
        )

    def _iter_declarations(
        self,
        roots: Iterable[DepDecl],
        *,
        reverse: bool,
        recursive: bool,
        include_optional: bool,
    ) -> Iterator[DepDecl]:
        index = self._reverse if reverse else self._forward
        expanded: set[str] = set()

        def successors(item: DepDecl) -> Iterable[DepDecl]:
            name = item.metadata.name if reverse else item.spec.name
            if not recursive or name in expanded:
                return ()
            expanded.add(name)
            # NoGraphs pushes successors onto a stack. Reverse them to retain YAML order.
            return (d for d in reversed(index.get(name, ())) if include_optional or not d.optional)

        starts = (d for d in roots if include_optional or not d.optional)
        traversal = nog.TraversalDepthFirst(lambda item, _: successors(item))
        return iter(traversal.start_from(start_vertices=starts, report=nog.DFSEvent.ENTERING))


def reachable[T](graph: Mapping[T, AbstractSet[T]], roots: Iterable[T]) -> set[T]:
    starts = set(roots)
    traversal = nog.TraversalBreadthFirst(lambda node, _: graph.get(node, ()))
    return starts.union(traversal.start_from(start_vertices=starts))
