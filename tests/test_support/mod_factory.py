"""Factories for Mod scan snapshots in tests."""

from pathlib import Path

from berries.game.content import ContentPath
from berries.game.everest import Dependency, ModMetadata, Version
from berries.game.mod_scan import ScannedMod
from berries.game.mods import InstalledMod, LocalMod


def make_scanned_mod(
    *,
    path: str | Path,
    metadata_name: str,
    metadata_version: str | None,
    dependencies: list[Dependency] | None = None,
    optional_dependencies: list[Dependency] | None = None,
    collab_id: str | None = None,
    dialogs: dict[str, dict[str, str]] | None = None,
    maps: list[ContentPath] | None = None,
) -> ScannedMod:
    """Build a one-entry manifest for tests unrelated to manifest parsing."""
    metadata = ModMetadata(
        name=metadata_name,
        version=None if metadata_version is None else Version.parse(metadata_version),
        dependencies=tuple(dependencies or ()),
        optional_dependencies=tuple(optional_dependencies or ()),
    )
    return ScannedMod.model_validate(
        {
            'mod': LocalMod(path),
            'is_archive': Path(path).name.endswith('.zip'),
            'manifest': (metadata,),
            'collab_id': collab_id,
            'dialogs': dialogs or {},
            'map_files': maps or (),
        }
    )


def make_metadata(
    name: str, *required: str, optional: tuple[str, ...] = (), version: str = '1.0'
) -> ModMetadata:
    """Read synthetic dependency arguments as Name or Name@Version."""

    def dep(s: str) -> Dependency:
        label, _, v = s.partition('@')
        return Dependency(name=label, version=Version.parse(v) if v else None)

    return ModMetadata(
        name=name,
        version=Version.parse(version),
        dependencies=tuple(map(dep, required)),
        optional_dependencies=tuple(map(dep, optional)),
    )


def make_installed_mod(file: str, *entries: ModMetadata) -> InstalledMod:
    return InstalledMod(mod=LocalMod(file), manifest=entries, is_archive=True)
