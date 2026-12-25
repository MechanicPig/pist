"""Command-line interface for local Celeste installations."""

import sys
lazy from collections.abc import Sequence

from cyclopts import App, Parameter

from berries.game.content import BadContentEntry
from berries.game.dialog import DialogReadError
from berries.game.mods.scanner import ModScanError
from berries.utils import format_error

from .config import defaults

app = App(
    config=defaults,
    name='berries',
    help="""查询本地 Celeste 安装、地图和 Dialog，管理 Everest Mod。

    在子命令后加 --help 查看用法。用 -g 指定含 Content 的游戏目录，也可先保存默认值。

        berries config set -g "D:/Games/Celeste" --lang zh-cn
        berries info --json
        berries mods enable --help

    每项参数依次取命令行、项目配置、用户配置、内置默认值。用 berries config show 查看来源。
    """,
    version_flags=(),
    default_parameter=Parameter(negative=False, json_list=False),
)
app.command(
    'berries.cli.config:app',
    name='config',
    help="""查看和设置常用参数。

    用户配置 berries-cli.json 位于 Berries 数据目录，可用 BERRIES_DATA_DIR 指定目录。
    项目配置只读取从当前目录向上找到的第一份 .berries-cli.json，最多查到 Git 仓库根目录。
    项目设置优先，命令行可临时覆盖单项，例如用 --no-json 切回文本。

        berries config set --project -g "D:/Games/Celeste-TAS" --output json
        berries config show
        berries config unset --project output
    """,
)
app.command('berries.cli.dialog:app', name='dialog', help='查询 Dialog 定义和覆盖来源。')
app.command(
    'berries.cli.installation:info',
    name='info',
    help="""检测游戏、Everest 版本与数据目录。

    始终读取实际安装，忽略依赖检查的版本设置。版本未知时显示 null，
    用 has_assembly 和 has_mod_loader 判断是否检测到游戏程序集和加载器。
    """,
)
app.command(
    'berries.cli.maps:app',
    name='maps',
    help="""搜索地图，追踪覆盖，查询地图内容。

    rooms、entities、solids 和 meta 可按完整 SID 和面查询已加载的地图，或直接读取
    .bin、目录和 ZIP 文件，无需安装。目录会递归查找，Mod 从 Maps/ 开始查找。
    批量查询用 source 和 map 区分来源。--json 输出数组，警告写入标准错误。

        berries maps rooms --sid Celeste/1-ForsakenCity -r 7 -r 11z
        berries maps entities Example.zip --map "Maps/*/Map.bin" --count
    """,
)
app.command(
    'berries.cli.mods:app',
    name='mods',
    help="""检查并管理本地 Everest Mod。

    一个 Mod 是 Mods 下的一个 ZIP 或目录，可提供多个模块。文件名和模块名均区分大小写。
    启停默认预览，只有 --apply 写回黑名单。增删只预览，不改动 Mod 文件。

    默认按官方 Everest 规则静态推演，不运行 DLL。依赖检查自动检测游戏和加载器版本，
    版本未知时假设兼容。跳过读取失败的 Mod 可能遗漏依赖者。

    成功返回 0，发现依赖缺口、加载问题或求解失败返回 1，参数、目标或文件错误返回 2。
    """,
)


def main(argv: Sequence[str] | None = None) -> int:
    tokens = sys.argv[1:] if argv is None else argv
    try:
        return _run(tokens)
    except (ModScanError, BadContentEntry, DialogReadError, OSError, ValueError) as error:
        print(f'错误 {format_error(error)}', file=sys.stderr)
        if isinstance(error, ModScanError) and tokens[0] == 'mods':
            print(
                '使用 --skip-unreadable 可跳过读取失败的包，依赖分析可能不完整。', file=sys.stderr
            )
        return 2


def _run(tokens: Sequence[str]) -> int:
    command, bound, _ = app.parse_args(tokens)
    if command == app.help_print:
        if not any(flag in tokens for flag in app.help_flags):
            app.help_print(tokens, console=app.error_console)
            raise SystemExit(2)
        command(*bound.args, **bound.kwargs)
        return 0
    # Cyclopts also accepts --apply=yes. Only standalone flags authorize writes.
    options = tokens[: tokens.index('--')] if '--' in tokens else tokens
    for name in ('apply', 'allow_issues'):
        flag = '--' + name.replace('_', '-')
        if name in bound.arguments and flag not in options:
            print(f'错误 请单独使用 {flag}，不接受附加值或其他拼写。', file=sys.stderr)
            raise SystemExit(2)
    return command(*bound.args, **bound.kwargs)
