"""Static model of Everest's metadata registration and one-time package crawls."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from berries.game import everest

from .inventory import InstalledMod, Provider
from .requirements import BUILTINS, DependencyIssue, EffectiveDep, iter_effective_deps


@dataclass(frozen=True)
class ModLoadingIssue:
    """One manifest entry excluded from loading by unresolved dependencies."""

    mod: InstalledMod
    provider: Provider
    required: tuple[DependencyIssue, ...]
    optional: tuple[DependencyIssue, ...]

    @property
    def metadata(self) -> everest.ModMetadata:
        return self.provider.metadata


@dataclass(frozen=True)
class ModLoading[M: InstalledMod = InstalledMod]:
    """Successful crawls in order, registered modules and still-delayed entries."""

    mods: tuple[M, ...]
    metadata: Mapping[str, everest.ModMetadata]
    issues: tuple[ModLoadingIssue, ...]
    providers: Mapping[str, Provider]
    duplicates: tuple[Provider, ...]


@dataclass(frozen=True, eq=False)
class _Entry[M: InstalledMod]:
    mod: M
    provider: Provider
    deps: tuple[EffectiveDep, ...]


class _Loader[M: InstalledMod]:
    def __init__(self, versions: Mapping[str, everest.Version]) -> None:
        if unknown := versions.keys() - BUILTINS:
            raise ValueError(f'Unknown engine names: {sorted(unknown)}')
        self.engines = {
            name: everest.ModMetadata(name=name, version=version)
            for name, version in versions.items()
        }
        self.providers: dict[str, Provider] = {}
        self.duplicates: list[Provider] = []
        self.crawled: dict[Path, M] = {}
        self.pending: list[_Entry[M]] = []

    def _loaded(self, dep: EffectiveDep) -> everest.ModMetadata | None:
        if dep.builtin:
            return self.engines.get(dep.name)
        provider = self.providers.get(dep.name)
        return provider.metadata if provider is not None else None

    def _satisfied(self, dep: EffectiveDep) -> bool:
        loaded = self._loaded(dep)
        if loaded is None:
            return dep.builtin  # An unspecified engine version is assumed compatible.
        return dep.accepts(loaded.version or everest.DEFAULT_VERSION)

    def _blocking(self, dep: EffectiveDep, *, final: bool) -> bool:
        if self._satisfied(dep):
            return False
        return (
            not final
            or not dep.optional
            or dep.presence_name in BUILTINS
            or dep.presence_name in self.providers
        )

    def _ready(self, entry: _Entry[M], *, final: bool) -> bool:
        return not any(self._blocking(dep, final=final) for dep in entry.deps)

    def _register(self, entry: _Entry[M]) -> None:
        provider = entry.provider
        if provider.name in self.providers:
            self.duplicates.append(provider)
            return
        self.crawled.setdefault(entry.mod.path, entry.mod)
        self.providers[provider.name] = provider

    def consider(self, mod: M, provider: Provider) -> None:
        metadata = provider.metadata
        if metadata.name in self.providers or metadata.name in BUILTINS:
            self.duplicates.append(provider)
            return
        entry = _Entry(mod, provider, tuple(iter_effective_deps(metadata)))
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
            other = first.get(dep.presence_name)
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
        required: list[DependencyIssue] = []
        optional: list[DependencyIssue] = []
        for dep in entry.deps:
            if self._blocking(dep, final=True):
                issues = optional if dep.optional else required
                issues.append(DependencyIssue(dep.dependency, self._loaded(dep)))
        return ModLoadingIssue(entry.mod, entry.provider, tuple(required), tuple(optional))


def resolve_mod_loading[M: InstalledMod](
    mods: Iterable[M], *, builtin_versions: Mapping[str, everest.Version] = frozendict()
) -> ModLoading[M]:
    """Replay enabled packages in scanner order, assuming working DLLs."""
    loader: _Loader[M] = _Loader(builtin_versions)
    for mod in mods:
        for provider in mod.iter_providers():
            loader.consider(mod, provider)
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
