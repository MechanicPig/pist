"""Everest's effective requirements, aliases and version compatibility."""

from dataclasses import dataclass, replace
lazy from collections.abc import Container, Iterator, Mapping
lazy from pathlib import Path
lazy from typing import Self

from berries.game.assemblies import AssemblyInfo
from berries.game.mods.manifest import DEFAULT_VERSION
from berries.game.version import DUMMY_VERSION
lazy from berries.game.mods.manifest import ModuleMeta, ModuleSpec
lazy from berries.game.version import Version

BUILTINS = frozenset({'Everest', 'Celeste'})
IGNORED_DEPENDENCY_NAMES = BUILTINS | {'EverestCore'}


@dataclass(frozen=True)
class BuiltinVersions:
    """Versions used for dependency checks. None leaves compatibility assumed."""

    game: Version | None = None
    mod_loader: Version | None = None

    @classmethod
    def from_game_dir(cls, game_dir: Path) -> Self:
        return cls.from_assembly(AssemblyInfo.from_game_dir(game_dir))

    @classmethod
    def from_assembly(cls, info: AssemblyInfo | None) -> Self:
        """Reuse detection, omitting placeholder versions but keeping real dev builds."""
        if info is None:
            return cls()
        game, loader = info.game_version, info.mod_loader_version
        return cls(
            game=None if game.text == DUMMY_VERSION.text else game,
            mod_loader=None if loader is None or loader.text == DUMMY_VERSION.text else loader,
        )

    def override(self, other: BuiltinVersions) -> Self:
        """Apply only the versions specified in other."""
        return replace(
            self,
            game=other.game if other.game is not None else self.game,
            mod_loader=other.mod_loader if other.mod_loader is not None else self.mod_loader,
        )

    def version_for(self, name: str) -> Version | None:
        """Look up an effective module name after resolving manifest aliases."""
        match name:
            case 'Celeste':
                return self.game
            case 'Everest':
                return self.mod_loader
            case _:
                return None


def is_mod_dependency(name: str) -> bool:
    """Return whether a manifest dependency belongs in the local Mod graph."""
    return name not in IGNORED_DEPENDENCY_NAMES


@dataclass(frozen=True)
class Dependency:
    """A manifest dependency with its engine aliases resolved.

    ``spec.name`` preserves the spelling in the manifest. ``name`` identifies
    the module whose version must satisfy the requirement. For example,
    ``EverestCore`` always resolves to ``Everest``. The legacy name ``API`` resolves
    to ``Everest`` only as the first required core dependency.
    """

    spec: ModuleSpec
    name: str
    optional: bool

    @property
    def is_builtin(self) -> bool:
        return self.name in BUILTINS

    def accepts(self, version: Version | None) -> bool:
        """Assume compatibility only when an engine version is unspecified."""
        if version is None:
            return self.is_builtin
        return version.is_compatible_with(self.spec.version or DEFAULT_VERSION)

    def is_skippable(self, registered: Container[str] = ()) -> bool:
        """Whether an unsatisfied dependency may be skipped given the registered names."""
        return self.optional and self.spec.name not in BUILTINS and self.spec.name not in registered

    def find_delayed[T](self, candidates: Mapping[str, T]) -> T | None:
        """Find a pending module that can affect registration of this consumer."""
        # EverestCore uses the engine's version but waits for a mod of its own name.
        name = self.spec.name if self.spec.name == 'EverestCore' else self.name
        return candidates.get(name)


def _target_name(name: str, *, legacy_api: bool = False) -> str:
    if name == 'EverestCore' or (legacy_api and name == 'API'):
        return 'Everest'
    return name


def iter_deps(metadata: ModuleMeta) -> Iterator[Dependency]:
    """Interpret dependencies in manifest order, resolving the first required core alias."""
    legacy_api = True
    for spec in metadata.dependencies:
        name = _target_name(spec.name, legacy_api=legacy_api)
        if name == 'Everest':
            legacy_api = False
        yield Dependency(spec, name, False)
    for spec in metadata.optional_dependencies:
        yield Dependency(spec, _target_name(spec.name), True)


def iter_unique_deps(metadata: ModuleMeta) -> Iterator[Dependency]:
    """Keep the first equivalent requirement after resolving position-dependent API aliases."""
    return iter(dict.fromkeys(iter_deps(metadata)))


def iter_required_modules(metadata: ModuleMeta) -> Iterator[ModuleSpec]:
    for dep in iter_unique_deps(metadata):
        if dep.optional:
            return
        if not dep.is_builtin:
            yield dep.spec


def satisfies(metadata: ModuleMeta, dep: ModuleSpec | Dependency) -> bool:
    """Check a candidate's name and version against a request or interpreted dependency."""
    if metadata.name != dep.name:
        return False
    version = metadata.version or DEFAULT_VERSION
    if isinstance(dep, Dependency):
        return dep.accepts(version)
    return version.is_compatible_with(dep.version or DEFAULT_VERSION)
