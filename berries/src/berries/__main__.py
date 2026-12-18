"""Command-line interface for local Celeste installations."""

import argparse
import sys
from collections.abc import Sequence

from .game.mod_scan import ModScanError
from .game.mods.cli import add_mod_commands, run_mod_command
from .utils import format_error


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='berries')
    commands = parser.add_subparsers(required=True)
    add_mod_commands(commands.add_parser('mods', help='检查并管理本地 Everest Mod'))
    args = parser.parse_args(argv)
    try:
        return run_mod_command(args)
    except (ModScanError, OSError, ValueError) as error:
        print(f'错误 {format_error(error)}', file=sys.stderr)
        if isinstance(error, ModScanError):
            print(
                '使用 --skip-unreadable 可跳过读取失败的包，依赖分析可能不完整。', file=sys.stderr
            )
        return 2


if __name__ == '__main__':
    sys.exit(main())
