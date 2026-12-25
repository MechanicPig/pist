"""Read installation facts independently of Mod solver overrides."""

from berries.game.installation import GameInstallation
from berries.game.mods.paths import mod_loader_data_dir, mods_dir
from berries.game.version import DUMMY_VERSION
lazy from berries.game.version import Version

from .output import show_info
lazy from .arguments import GameDir, JsonOutput


def _version(version: Version | None) -> str | None:
    return version.text if version is not None and version.text != DUMMY_VERSION.text else None


def info(*, game_dir: GameDir, as_json: JsonOutput = False) -> int:
    """检测安装版本和实际目录。未识别的版本显示为 null。"""
    if not game_dir.is_dir():
        raise ValueError(f'游戏目录不存在 {game_dir}')
    game = GameInstallation(game_dir)
    loader = game.mod_loader
    show_info(
        {
            'game_dir': str(game_dir.absolute()),
            'has_assembly': game.assembly_info is not None,
            'celeste_version': _version(game.version),
            'has_mod_loader': loader is not None,
            'everest_version': _version(loader.version) if loader is not None else None,
            'data_dir': str(mod_loader_data_dir(game_dir).absolute()),
            'mods_dir': str(mods_dir(game_dir).absolute()),
        },
        as_json=as_json,
    )
    return 0
