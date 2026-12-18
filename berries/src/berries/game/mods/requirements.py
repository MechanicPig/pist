"""Everest's effective requirements, aliases and version compatibility."""

from collections.abc import Iterator
from dataclasses import dataclass

from berries.game import everest

BUILTINS = frozenset({'Everest', 'Celeste'})


@dataclass(frozen=True)
class DependencyIssue:
    """An unsatisfied dependency and the version actually loaded, if present."""

    dependency: everest.Dependency
    loaded: everest.ModMetadata | None


@dataclass(frozen=True)
class EffectiveDep:
    """Raw declaration, name after PostParse and name used by TryGetDependency."""

    dependency: everest.Dependency
    presence_name: str
    optional: bool

    @property
    def name(self) -> str:
        return 'Everest' if self.presence_name == 'EverestCore' else self.presence_name

    @property
    def builtin(self) -> bool:
        return self.name in BUILTINS

    def accepts(self, version: everest.Version) -> bool:
        return version.is_compatible_with(self.dependency.version or everest.DEFAULT_VERSION)


def iter_effective_deps(metadata: everest.ModMetadata) -> Iterator[EffectiveDep]:
    """PostParse stops rewriting API at the first core requirement."""
    found_core = False
    for dep in metadata.dependencies:
        name = dep.name
        if not found_core and name in ('API', 'Everest', 'EverestCore'):
            found_core = True
            if name == 'API':
                name = 'Everest'
        yield EffectiveDep(dep, name, False)
    for dep in metadata.optional_dependencies:
        yield EffectiveDep(dep, dep.name, True)


def iter_required_mods(metadata: everest.ModMetadata) -> Iterator[everest.Dependency]:
    for dep in iter_effective_deps(metadata):
        if dep.optional:
            return
        if not dep.builtin:
            yield dep.dependency


def satisfies(metadata: everest.ModMetadata, dep: everest.Dependency) -> bool:
    return metadata.name == dep.name and (
        metadata.version or everest.DEFAULT_VERSION
    ).is_compatible_with(dep.version or everest.DEFAULT_VERSION)
