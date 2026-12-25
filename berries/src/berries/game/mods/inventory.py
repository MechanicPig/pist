"""Local mods and the modules declared by their manifests."""

from dataclasses import dataclass
lazy from collections.abc import Iterable, Iterator
lazy from pathlib import Path
lazy from typing import Annotated, Self

from pydantic import BaseModel, Field, computed_field
lazy from pydantic import InstanceOf, ValidateAs

lazy from .local import LocalMod
lazy from .manifest import Manifest, ModuleMeta, ModuleSpec


class ModInfo(BaseModel, frozen=True, validate_by_name=True):
    """The source kind and manifest of a local mod, installed or pending addition."""

    # Keep the live mod in memory and the flat path in the inventory.
    mod: InstanceOf[LocalMod] | Annotated[LocalMod, ValidateAs(Path, LocalMod)] = Field(
        validation_alias='path', exclude=True
    )
    manifest: Manifest
    is_archive: bool

    @computed_field
    @property
    def filename(self) -> str:
        return self.mod.filename

    @computed_field
    @property
    def path(self) -> Path:
        return self.mod.path

    @property
    def primary(self) -> ModuleMeta | None:
        """Return the first manifest entry, or None for an empty manifest."""
        return self.manifest[0] if self.manifest else None

    @property
    def module_names(self) -> list[str]:
        """Return module names in manifest order, including duplicates."""
        return [meta.name for meta in self.manifest]

    def iter_providers(self) -> Iterator[Provider[Self]]:
        for i in range(len(self.manifest)):
            yield Provider(self, i)

    def iter_dependencies(self) -> Iterator[ModuleSpec]:
        """Yield required dependencies declared by every manifest entry."""
        for metadata in self.manifest:
            yield from metadata.dependencies

    def iter_optional_dependencies(self) -> Iterator[ModuleSpec]:
        """Yield optional dependencies declared by every manifest entry."""
        for metadata in self.manifest:
            yield from metadata.optional_dependencies


class Provider[M: ModInfo = ModInfo]:
    """One module declaration identified by its source mod and manifest index."""

    def __init__(self, mod: M, index: int) -> None:
        if not 0 <= index < len(mod.manifest):
            raise IndexError(index)
        self._mod = mod
        self._index = index

    @property
    def mod(self) -> M:
        return self._mod

    @property
    def index(self) -> int:
        return self._index

    @property
    def filename(self) -> str:
        return self.mod.filename

    @property
    def metadata(self) -> ModuleMeta:
        return self.mod.manifest[self.index]

    @property
    def name(self) -> str:
        return self.metadata.name

    def __hash__(self) -> int:
        # File and position identify the entry within a single inventory.
        return hash((self.filename, self.index))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Provider):
            return NotImplemented
        return self.index == other.index and (
            self.mod is other.mod
            or (self.filename == other.filename and self.metadata == other.metadata)
        )

    def __repr__(self) -> str:
        return f'<Provider filename={self.filename!r} index={self.index} name={self.name!r}>'


def select_enabled_mods[M: ModInfo](
    mods: Iterable[M], disabled_filenames: Iterable[str]
) -> list[M]:
    """Filter a manifest or content scan in discovery order."""
    disabled = set(disabled_filenames)
    return [mod for mod in mods if mod.filename not in disabled]


@dataclass(frozen=True)
class ModInventory:
    """All successfully read mods, including disabled ones, in discovery order."""

    mods: tuple[ModInfo, ...]
    disabled_filenames: tuple[str, ...]
    skipped_filenames: tuple[str, ...] = ()
    occupied_filenames: frozenset[str] = frozenset()

    @property
    def enabled_mods(self) -> list[ModInfo]:
        return select_enabled_mods(self.mods, self.disabled_filenames)
