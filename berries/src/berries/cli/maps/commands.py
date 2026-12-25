"""Catalog searches and read-only map queries."""

from dataclasses import dataclass
lazy from collections.abc import Iterator
lazy from pathlib import Path
lazy from typing import Annotated, Literal

from cyclopts import App
lazy from cyclopts import Parameter

from berries.cli.output import show_rows
from berries.game.levels import LevelSide
lazy from berries.cli.arguments import DecimalInt, GameDir, JsonOutput, OptionalChoice

from . import catalog, inspection, sources

app = App(name='maps', version_flags=())
type _Side = OptionalChoice[Literal['A', 'B', 'C']]
type _Bounds = tuple[DecimalInt, DecimalInt, DecimalInt, DecimalInt]
type _Rooms = Annotated[list[str] | None, Parameter(alias='-r', help='文件或游戏内房间名，可重复')]
type _Paths = Annotated[
    list[Path] | None,
    Parameter(metavar='SOURCE', help='一个或多个 .bin、目录、Mod ZIP，或改用 --sid'),
]


@dataclass(frozen=True)
class _SourceOptions:
    game_dir: Annotated[GameDir | None, Parameter(help='按 SID 查询时的游戏目录')] = None
    sid: Annotated[str | None, Parameter(help='按完整 SID 选择地图，有歧义时改用文件路径')] = None
    side: Annotated[_Side, Parameter(help='按 SID 查询的面，默认 A')] = None
    pattern: Annotated[
        str | None, Parameter(name='--map', help='按相对路径筛选文件，区分大小写，支持 * 和 ?')
    ] = None

    def select(self, paths: list[Path] | None) -> Iterator[sources.MapSource]:
        return sources.select(
            paths or (),
            sid=self.sid,
            side=LevelSide[self.side] if self.side else None,
            game_dir=self.game_dir,
            pattern=self.pattern,
        )


type _Source = Annotated[_SourceOptions, Parameter(name='*')]
_DEFAULT_SOURCE = _SourceOptions()


@app.command
def overrides(*, game_dir: GameDir, as_json: JsonOutput = False) -> int:
    """按资源加载顺序列出同一地图路径的每次覆盖。

    map 是地图相对路径，previous 和 replacement 分别是替换前后的来源。
    三个 Mod 依次提供同一路径时显示两次替换。不同路径组装到同一关卡不算覆盖。

        berries maps overrides --json
    """
    show_rows(catalog.overrides(game_dir), as_json=as_json)
    return 0


@app.command(name='list')
def list_maps(
    query: str = '',
    /,
    *,
    game_dir: GameDir,
    lang: str = 'en',
    side: _Side = None,
    as_json: JsonOutput = False,
) -> int:
    """搜索游戏中已加载的地图，包含隐藏地图集。

    按片段匹配，忽略大小写。结果包含 SID、面和实际来源，保留显式留空的标题。

        berries maps list 天空度假山庄 --side A --json

    Args:
        query: 搜索 SID、中英文标题、地图集、模块名和文件名，省略时列出全部。
        lang: 显示语言，缺少翻译时回退到英语。
        side: 只列出指定面。
    """
    rows = catalog.search(game_dir, query, lang, LevelSide[side] if side else None)
    show_rows(rows, as_json=as_json)
    return 0


@app.command
def rooms(
    paths: _Paths = None,
    /,
    *,
    source: _Source = _DEFAULT_SOURCE,
    room: _Rooms = None,
    at: tuple[DecimalInt, DecimalInt] | None = None,
    attrs: bool = False,
    as_json: JsonOutput = False,
) -> int:
    """列出房间边界、出生点和实体及触发器数。

    room 是文件原名，runtime_name 是游戏内名称。bounds 按左、上、右、下给出世界像素
    边界，不含右边和下边。按游戏规则将高度 184 调整为 180。

        berries maps rooms --sid Celeste/1-ForsakenCity --at 2600 -1490 --attrs

    Args:
        at: 只列出包含世界坐标 X Y 的房间。
        attrs: 附上原始房间属性。
    """
    rows = inspection.rooms(source.select(paths), room, at=at, attrs=attrs)
    show_rows(rows, as_json=as_json)
    return 0


@app.command
def solids(
    paths: _Paths = None,
    /,
    *,
    source: _Source = _DEFAULT_SOURCE,
    room: _Rooms = None,
    bounds: _Bounds | None = None,
    as_json: JsonOutput = False,
) -> int:
    """逐行列出连续的非零前景瓦片。

    每格 8 像素，世界坐标矩形不含右边和下边。只读文件内地形，不含房间外填充和动态碰撞。

        berries maps solids Map.bin -r 7 --bounds 2590 -1512 140 49 --json

    Args:
        bounds: 世界坐标 X Y 宽 高，宽高为正。返回与此区域相交的完整区间。
    """
    show_rows(inspection.solids(source.select(paths), room, bounds), as_json=as_json)
    return 0


@app.command
def entities(
    paths: _Paths = None,
    /,
    *,
    source: _Source = _DEFAULT_SOURCE,
    room: _Rooms = None,
    group: OptionalChoice[inspection.Group] = None,
    name: Annotated[list[str] | None, Parameter(alias='-n')] = None,
    contains: str | None = None,
    attr: list[tuple[str, str]] | None = None,
    bounds: _Bounds | None = None,
    count: bool = False,
    by_attr: str | None = None,
    as_json: JsonOutput = False,
) -> int:
    """查询地图中的实体和触发器，保留原始属性与节点顺序。

    attrs 和 nodes 使用房间局部坐标。world_x 和 world_y 是放置点的世界像素坐标，
    缺少坐标时为 null。

        berries maps entities Example.zip -n crushBlock --attr chillout true
        berries maps entities Maps -n jumpThru --by-attr texture --json

    Args:
        group: 只查 entities 或 triggers。
        name: 精确名称，重复指定时匹配任意一个。
        contains: 名称中包含的文本，区分大小写。
        attr: 属性名和属性值，可重复，所有条件必须满足。
        bounds: 世界坐标 X Y 宽 高，宽高为正。按放置点筛选，不含右边和下边。
        count: 按地图、分组和名称统计。
        by_attr: 再按指定属性值统计，缺失值 null 与空字符串分别计数。
    """
    selector = inspection.EntityFilter(room, group, name, contains, attr, bounds)
    rows = selector.records(source.select(paths), count=count, by_attr=by_attr)
    show_rows(rows, as_json=as_json)
    return 0


@app.command
def meta(
    paths: _Paths = None,
    /,
    *,
    source: _Source = _DEFAULT_SOURCE,
    as_json: JsonOutput = False,
) -> int:
    """查看包名、内嵌 meta 属性和同名 .meta.yaml 原文。

    meta 和 sidecar 分别输出，不合并。缺失时为 null。
    """
    show_rows(inspection.metadata(source.select(paths)), as_json=as_json)
    return 0
