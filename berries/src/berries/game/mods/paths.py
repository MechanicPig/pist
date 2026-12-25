"""Locate Everest data directories and local mods without creating them."""

lazy from pathlib import Path

from platformdirs import user_data_path

MODS_DIRNAME = 'Mods'


def mod_loader_data_dir(game_dir: Path) -> Path:
    if (game_dir / 'EverestXDGFlag').is_file():
        return user_data_path('Everest', appauthor=False)
    return game_dir


def mods_dir(game_dir: Path) -> Path:
    return mod_loader_data_dir(game_dir) / MODS_DIRNAME


def resolve_mod_path(path: Path) -> Path:
    """Give . and .. a mod filename while preserving explicitly named links."""
    return path.resolve() if path.name in ('', '..') else path
