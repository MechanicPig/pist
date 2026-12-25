"""Factories for Mod scan snapshots in tests."""

from pathlib import Path
lazy from collections.abc import Iterable

from berries.game.mods import LocalMod
from berries.game.mods.inventory import ModInfo
from berries.game.mods.manifest import ModuleMeta, ModuleSpec
from berries.game.mods.scanner import ModSnapshot
from berries.game.version import Version
lazy from berries.game.content import ContentPath
lazy from berries.game.dialog.types import DialogDefinitions


def make_mod_snapshot(
    *,
    path: str | Path,
    metadata_name: str,
    metadata_version: str | None,
    dependencies: Iterable[ModuleSpec] | None = None,
    optional_dependencies: Iterable[ModuleSpec] | None = None,
    collab_id: str | None = None,
    dialogs: DialogDefinitions | None = None,
    maps: Iterable[ContentPath] | None = None,
) -> ModSnapshot:
    """Build a one-entry manifest for tests unrelated to manifest parsing."""
    metadata = ModuleMeta(
        name=metadata_name,
        version=None if metadata_version is None else Version(metadata_version),
        dependencies=tuple(dependencies or ()),
        optional_dependencies=tuple(optional_dependencies or ()),
    )
    return ModSnapshot.model_validate(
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
    name: str, *required: str, optional: Iterable[str] = (), version: str = '1.0'
) -> ModuleMeta:
    """Read synthetic dependency arguments as Name or Name@Version."""

    def dep(s: str) -> ModuleSpec:
        label, _, v = s.partition('@')
        return ModuleSpec(name=label, version=Version(v) if v else None)

    return ModuleMeta(
        name=name,
        version=Version(version),
        dependencies=tuple(map(dep, required)),
        optional_dependencies=tuple(map(dep, optional)),
    )


def make_mod_info(file: str, *entries: ModuleMeta) -> ModInfo:
    return ModInfo(mod=LocalMod(file), manifest=entries, is_archive=True)
