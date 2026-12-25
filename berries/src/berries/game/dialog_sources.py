"""Trace a Dialog key across the original game and individual Mod files."""

from dataclasses import dataclass, replace
lazy from pathlib import Path, PurePath
lazy from typing import Literal

from collex import CaseFoldDict

import berries.filesystem as fs

from . import content, dialog
from .installation import GameInstallation
from .mods.dependencies import BuiltinVersions, resolve_mod_loading
from .mods.paths import mods_dir
from .mods.scanner import ModScanner
lazy from .mods.dependencies import LoadingStrategy
lazy from .mods.inventory import ModInfo
lazy from .mods.local import LocalMod
lazy from .mods.selection import ModSelection


@dataclass(frozen=True)
class DialogDefinition:
    """One physical definition. Order zero is vanilla, inactive sources have no order."""

    mod: LocalMod | None
    path: PurePath | fs.CompositePath
    line: int
    key: str
    raw: str
    order: int | None = None
    state: Literal['overridden', 'effective', 'unloaded', 'disabled'] = 'unloaded'


@dataclass
class DialogTrace:
    """Active definitions in override order, followed by any inactive matches."""

    definitions: list[DialogDefinition]
    value: str | None


@dataclass
class _Source:
    entries: dialog.Dialog
    matches: list[DialogDefinition]


def _read_source(root: fs.FSPath, lang: str, wanted: str, mod: LocalMod | None) -> _Source:
    entries: dialog.Dialog = CaseFoldDict()
    matches: list[DialogDefinition] = []
    for path in content.iter_dialog_files(root, languages=(lang,)):
        try:
            text = path.read_bytes().decode('utf-8' if mod is None else 'utf-8-sig')
        except (UnicodeDecodeError,) + fs.read_errors(path) as error:
            raise dialog.DialogReadError(fs.location(path), error) from error
        for line, key, raw in dialog.iter_definitions(text):
            entries[key] = raw
            if key.casefold() == wanted:
                matches.append(DialogDefinition(mod, fs.location(path), line, key, raw))
    return _Source(entries, matches)


def trace_dialog(
    game_dir: Path,
    key: str,
    *,
    lang: str = 'en',
    include_disabled: bool = False,
    selection: ModSelection | None = None,
    loading_strategy: LoadingStrategy | None = None,
) -> DialogTrace:
    """Find all definitions of a key in one language and evaluate the winning text.

    Only active sources contribute to reference resolution. Missing keys return
    None, including when the only matches are inactive. No language fallback.
    """
    if not game_dir.is_dir():
        raise ValueError(f'Game directory does not exist: {game_dir!r}')
    if lang not in dialog.LANG_FILENAMES:
        raise ValueError(f'Unknown Dialog language: {lang!r}')
    game = GameInstallation(game_dir)
    wanted = key.casefold()
    active = [_read_source(game.vanilla.path, lang, wanted, None)]
    inactive: list[DialogDefinition] = []
    info = game.assembly_info
    if (info is None or info.has_mod_loader) and mods_dir(game_dir).exists():
        sources: dict[LocalMod, _Source] = {}
        enabled: list[ModInfo] = []
        for item, selected, source in ModScanner(game_dir).iter_mod_data(
            lambda reader: _read_source(reader.root, lang, wanted, reader.source),
            selection=selection,
            include_disabled=include_disabled,
        ):
            if selected:
                enabled.append(item)
                sources[item.mod] = source
            else:
                inactive.extend(replace(d, state='disabled') for d in source.matches)

        loading = resolve_mod_loading(
            enabled, builtin_versions=BuiltinVersions.from_assembly(info), strategy=loading_strategy
        )
        active.extend(sources.pop(item.mod) for item in loading.mods)
        for source in sources.values():
            inactive.extend(source.matches)

    definitions = [
        replace(d, order=i, state='overridden')
        for i, source in enumerate(active)
        for d in source.matches
    ]
    value = None
    if definitions:
        definitions[-1] = replace(definitions[-1], state='effective')
        catalog = dialog.Catalog.merge(
            dialog.Catalog.from_raw({lang: s.entries}) for s in active if s.entries
        )
        value = catalog[lang][key]
    definitions.extend(inactive)
    return DialogTrace(definitions, value)
