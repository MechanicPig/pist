"""Manifest facts for an installed physical package, independent of content scanning."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, InstanceOf, ValidateAs, computed_field

from berries.game import everest

from .local import LocalMod


@dataclass(frozen=True)
class Provider:
    """A specific manifest entry in a specific physical package."""

    filename: str
    # Filename and index already identify a row within one inventory.
    metadata: everest.ModMetadata = field(hash=False)
    index: int

    @property
    def name(self) -> str:
        return self.metadata.name


class InstalledMod(BaseModel, frozen=True, validate_by_name=True):
    """A physical package with its source kind and manifest at discovery time."""

    # Keep the live package in memory and the flat path in the inventory.
    mod: InstanceOf[LocalMod] | Annotated[LocalMod, ValidateAs(Path, LocalMod)] = Field(
        validation_alias='path', exclude=True
    )
    manifest: everest.Manifest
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
    def primary_metadata(self) -> everest.ModMetadata | None:
        """Return the first metadata entry, used for package display."""
        return self.manifest[0] if self.manifest else None

    @property
    def metadata_name(self) -> str | None:
        """Return the first metadata name, used as the package display name."""
        return self.primary_metadata.name if self.primary_metadata is not None else None

    @property
    def metadata_version(self) -> str | None:
        """Return the first metadata version, used for package display."""
        version = self.primary_metadata.version if self.primary_metadata is not None else None
        return None if version is None else str(version)

    @property
    def metadata_names(self) -> tuple[str, ...]:
        """Return every metadata name provided by this package."""
        return tuple(metadata.name for metadata in self.manifest)

    def iter_providers(self) -> Iterator[Provider]:
        for i, metadata in enumerate(self.manifest):
            yield Provider(self.filename, metadata, i)

    def iter_dependencies(self) -> Iterator[everest.Dependency]:
        """Yield required dependencies declared by every manifest entry."""
        for metadata in self.manifest:
            yield from metadata.dependencies

    def iter_optional_dependencies(self) -> Iterator[everest.Dependency]:
        """Yield optional dependencies declared by every manifest entry."""
        for metadata in self.manifest:
            yield from metadata.optional_dependencies


@dataclass(frozen=True)
class ModInventory:
    """All successfully read packages, including disabled ones, in discovery order."""

    mods: tuple[InstalledMod, ...]
    disabled_filenames: tuple[str, ...]
    skipped_filenames: tuple[str, ...] = ()
    occupied_filenames: frozenset[str] = frozenset()

    @property
    def enabled_mods(self) -> tuple[InstalledMod, ...]:
        disabled = set(self.disabled_filenames)
        return tuple(mod for mod in self.mods if mod.filename not in disabled)
