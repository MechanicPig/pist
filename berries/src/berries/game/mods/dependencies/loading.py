"""Static model of Everest's metadata registration and one-time mod crawls."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Protocol
lazy from collections.abc import Generator, Iterable, Mapping, Sequence
lazy from pathlib import Path

from berries.game.mods.manifest import ModuleMeta
lazy from berries.game.mods.inventory import ModInfo, Provider
lazy from berries.game.mods.manifest import ModuleSpec

from .requirements import BUILTINS, BuiltinVersions, iter_deps, satisfies
lazy from .requirements import Dependency


@dataclass(frozen=True)
class UnsatisfiedDep:
    """A blocking declaration and the loaded module's metadata, if present."""

    spec: ModuleSpec
    loaded: ModuleMeta | None


@dataclass(frozen=True)
class ModLoadingIssue:
    """One manifest entry excluded from loading by unresolved dependencies."""

    provider: Provider
    required: tuple[UnsatisfiedDep, ...]
    optional: tuple[UnsatisfiedDep, ...]

    @property
    def metadata(self) -> ModuleMeta:
        return self.provider.metadata


@dataclass(frozen=True)
class ModLoading[M: ModInfo = ModInfo]:
    """Successful crawls in order, registered modules and still-delayed entries."""

    mods: tuple[M, ...]
    metadata: Mapping[str, ModuleMeta]
    issues: tuple[ModLoadingIssue, ...]
    providers: Mapping[str, Provider[M]]
    duplicates: tuple[Provider[M], ...]


class LoadingStrategy(Protocol):
    """Replay the enabled mods in discovery order, preserving their original objects.

    Return resource crawl order in mods and registration order in providers.
    The solver may replay different selections, including the original baseline.
    """

    def __call__[M: ModInfo](
        self, mods: Sequence[M], /, *, builtin_versions: BuiltinVersions
    ) -> ModLoading[M]: ...


@dataclass(frozen=True, eq=False)
class _Entry[M: ModInfo]:
    provider: Provider[M]
    deps: tuple[Dependency, ...]


class _Loader[M: ModInfo]:
    def __init__(self, versions: BuiltinVersions) -> None:
        self.engines = {
            name: ModuleMeta(name=name, version=version)
            for name in BUILTINS
            if (version := versions.version_for(name)) is not None
        }
        self.providers: dict[str, Provider[M]] = {}
        self.duplicates: list[Provider[M]] = []
        self.crawled: dict[Path, M] = {}
        self.pending: list[_Entry[M]] = []

    def _loaded(self, dep: Dependency) -> ModuleMeta | None:
        if dep.is_builtin:
            return self.engines.get(dep.name)
        provider = self.providers.get(dep.name)
        return provider.metadata if provider is not None else None

    def _satisfied(self, dep: Dependency) -> bool:
        loaded = self._loaded(dep)
        return dep.accepts(None) if loaded is None else satisfies(loaded, dep)

    def _blocking(self, dep: Dependency, *, final: bool) -> bool:
        if self._satisfied(dep):
            return False
        return not final or not dep.is_skippable(self.providers)

    def _ready(self, entry: _Entry[M], *, final: bool) -> bool:
        return not any(self._blocking(dep, final=final) for dep in entry.deps)

    def _register(self, entry: _Entry[M]) -> None:
        provider = entry.provider
        if provider.name in self.providers:
            self.duplicates.append(provider)
            return
        self.crawled.setdefault(provider.mod.path, provider.mod)
        self.providers[provider.name] = provider

    def consider(self, provider: Provider[M]) -> None:
        metadata = provider.metadata
        if metadata.name in self.providers or metadata.name in BUILTINS:
            self.duplicates.append(provider)
            return
        entry = _Entry(provider, tuple(iter_deps(metadata)))
        if self._ready(entry, final=False):
            self._register(entry)
            self.retry(final=False)
        else:
            self.pending.append(entry)

    def _wait_for_optional(self, entry: _Entry[M], first: dict[str, _Entry[M]]) -> bool:
        """Check the first delayed provider, including its transitive dependencies."""
        stack = [dep for dep in entry.deps if dep.optional]
        if not stack:
            return False
        if not first:
            for other in self.pending:
                first.setdefault(other.provider.name, other)
        seen = {entry}
        while stack:
            dep = stack.pop()
            other = dep.find_delayed(first)
            if other is None or other in seen or self._satisfied(dep):
                continue
            if self._ready(other, final=True):
                return True
            seen.add(other)
            stack.extend(other.deps)
        return False

    def retry(self, *, final: bool) -> None:
        # Everest.CheckDependenciesOfDelayedMods restarts at index zero after each load.
        wait = final
        while self.pending:
            deferred = False
            first: dict[str, _Entry[M]] = {}
            for i, entry in enumerate(self.pending):
                if not self._ready(entry, final=final):
                    continue
                if wait and self._wait_for_optional(entry, first):
                    deferred = True
                    continue
                self._register(self.pending.pop(i))
                break
            else:
                if not deferred:
                    return
                # Optional cycles must not deadlock otherwise loadable entries.
                wait = False

    def issue(self, entry: _Entry[M]) -> ModLoadingIssue:
        required: list[UnsatisfiedDep] = []
        optional: list[UnsatisfiedDep] = []
        for dep in entry.deps:
            if self._blocking(dep, final=True):
                issues = optional if dep.optional else required
                issues.append(UnsatisfiedDep(dep.spec, self._loaded(dep)))
        return ModLoadingIssue(entry.provider, tuple(required), tuple(optional))


def load_everest[M: ModInfo](
    mods: Iterable[M], *, builtin_versions: BuiltinVersions = BuiltinVersions()
) -> ModLoading[M]:
    """Replay enabled mods in scanner order, assuming working DLLs."""
    loader: _Loader[M] = _Loader(builtin_versions)
    for mod in mods:
        for provider in mod.iter_providers():
            loader.consider(provider)
    loader.retry(final=True)
    return ModLoading(
        tuple(loader.crawled.values()),
        frozendict(
            (name, p.metadata)  # pyright: ignore[reportCallIssue]
            for name, p in loader.providers.items()
        ),
        tuple(loader.issue(entry) for entry in loader.pending),
        frozendict(loader.providers),  # pyright: ignore[reportCallIssue]
        tuple(loader.duplicates),
    )


_strategy = ContextVar[LoadingStrategy]('loading_strategy', default=load_everest)


@contextmanager
def loading_strategy_context(strategy: LoadingStrategy) -> Generator[None]:
    """Choose the default replay for this context, including embedded CLI commands."""
    with _strategy.set(strategy):
        yield


def resolve_mod_loading[M: ModInfo](
    mods: Iterable[M],
    *,
    builtin_versions: BuiltinVersions = BuiltinVersions(),
    strategy: LoadingStrategy | None = None,
) -> ModLoading[M]:
    """Use the explicit strategy, the current context, or official Everest by default."""
    if strategy is None:
        strategy = _strategy.get()
    return strategy(tuple(mods), builtin_versions=builtin_versions)
