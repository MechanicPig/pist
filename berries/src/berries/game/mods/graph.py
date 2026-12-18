"""Raw manifest declarations across the entire installation, in scan order."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import chain
from typing import Self

import nographs as nog

from berries.game.everest import Dependency, ModMetadata

from .inventory import InstalledMod, Provider


@dataclass(frozen=True, eq=False)
class DepDeclaration:
    """One occurrence in a manifest. Equal requirements can be declared more than once."""

    mod: InstalledMod
    provider: Provider
    dep: Dependency
    optional: bool

    @property
    def metadata(self) -> ModMetadata:
        return self.provider.metadata


class DepGraph:
    """Read-only declaration indexes built in input order or reused from an existing graph."""

    def __new__(cls, mods: Iterable[InstalledMod] | DepGraph = ()) -> Self:
        if isinstance(mods, DepGraph):
            if isinstance(mods, cls):
                return mods
            mods = mods.mods.values()
        graph = super().__new__(cls)
        graph._build(mods)
        return graph

    def _build(self, mods: Iterable[InstalledMod]) -> None:
        packages: dict[str, InstalledMod] = {}
        providers: dict[str, list[Provider]] = {}
        self._by_file: dict[str, list[DepDeclaration]] = {}
        self._forward: dict[str, list[DepDeclaration]] = {}
        self._reverse: dict[str, list[DepDeclaration]] = {}
        for mod in mods:
            if mod.filename in packages:
                raise ValueError(f'Duplicate physical filename: {mod.filename}')
            packages[mod.filename] = mod
            declarations: list[DepDeclaration] = []
            self._by_file[mod.filename] = declarations
            for provider in mod.iter_providers():
                metadata = provider.metadata
                providers.setdefault(metadata.name, []).append(provider)
                for optional, deps in (
                    (False, metadata.dependencies),
                    (True, metadata.optional_dependencies),
                ):
                    for dep in deps:
                        item = DepDeclaration(mod, provider, dep, optional)
                        declarations.append(item)
                        self._forward.setdefault(metadata.name, []).append(item)
                        self._reverse.setdefault(dep.name, []).append(item)
        self._mods = frozendict(packages)  # pyright: ignore[reportCallIssue]
        self._by_name = frozendict(
            (name, tuple(items))  # pyright: ignore[reportCallIssue]
            for name, items in providers.items()
        )

    @property
    def mods(self) -> Mapping[str, InstalledMod]:
        return self._mods

    @property
    def by_name(self) -> Mapping[str, tuple[Provider, ...]]:
        return self._by_name

    def providers(self, name: str) -> tuple[Provider, ...]:
        """Return all candidates for an exact module name, including disabled packages."""
        return self.by_name.get(name, ())

    def _direct_dependencies(self, mod: InstalledMod | str) -> Sequence[DepDeclaration]:
        if isinstance(mod, str):
            return self._forward.get(mod, ())
        if self.mods.get(mod.filename) is not mod:
            raise ValueError(f'Package does not belong to this dependency graph: {mod.filename}')
        return self._by_file[mod.filename]

    def iter_dependencies(
        self,
        mod: InstalledMod | str | Iterable[InstalledMod | str],
        *,
        recursive: bool = False,
        include_optional: bool = False,
    ) -> Iterator[DepDeclaration]:
        """Walk all requested packages or exact module names in one traversal."""
        roots = (mod,) if isinstance(mod, (str, InstalledMod)) else mod
        return self._iter_declarations(
            chain.from_iterable(self._direct_dependencies(root) for root in roots),
            reverse=False,
            recursive=recursive,
            include_optional=include_optional,
        )

    def iter_dependents(
        self, name: Iterable[str], *, recursive: bool = False, include_optional: bool = False
    ) -> Iterator[DepDeclaration]:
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
        roots: Iterable[DepDeclaration],
        *,
        reverse: bool,
        recursive: bool,
        include_optional: bool,
    ) -> Iterator[DepDeclaration]:
        index = self._reverse if reverse else self._forward
        expanded: set[str] = set()

        def successors(item: DepDeclaration) -> Iterable[DepDeclaration]:
            name = item.metadata.name if reverse else item.dep.name
            if not recursive or name in expanded:
                return ()
            expanded.add(name)
            # NoGraphs pushes successors onto a stack. Reverse them to retain YAML order.
            return (d for d in reversed(index.get(name, ())) if include_optional or not d.optional)

        starts = (d for d in roots if include_optional or not d.optional)
        traversal: nog.TraversalDepthFirst[DepDeclaration, None] = nog.TraversalDepthFirst(
            lambda item, _: successors(item)
        )
        return iter(traversal.start_from(start_vertices=starts, report=nog.DFSEvent.ENTERING))
