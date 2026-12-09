# Berries 使用指南

以下示例在仓库中通过 `uv run --package berries python ...` 执行，不依赖 Pist 的记录数据库、表格配置或 UI。入口参数使用 `pathlib.Path`；游戏目录指包含 `Content/` 的 Celeste 安装目录，而不是 `Mods/`。

## 接口层次

根包导出是常用入口的集合，不是所有可复用能力的清单；子模块按以下边界使用：

| 层次 | 接口与职责 |
| --- | --- |
| 公共读取与解释 | GameInstallation、CampaignCatalog、Map/Level/Campaign、Localization、存档 Reader、规则模型与分类、MapLayout、MapPreview。GameBananaClient 只承诺经 WEGFan 按 Mod 元数据名查询，不是完整 GameBanana API。 |
| 公开底层事实 | MapData/MapElement、ContentEntry/ContentPath、精确规则和结构化诊断。支持自定义检查器；调用方须遵守身份、可变性和资源所有权约定。Enders 原始映射保留协议键，不保证可无歧义地还原 SID 与 side。 |
| 高级预览扩展 | PreviewNavigation 的页面历史与目标加载、PreviewAssets 的资源选择、PreviewSession 的短期 loopback 会话可供应用组合。 |
| 内部传输与实现 | 预览 HTTP 路由、JSON 字段及请求响应模型（包括 OpenMapReq、EntranceResp 和 entrances() 的序列化适配）、WEGFan 搜索 envelope、ZIP 私有索引缓存、下划线符号。不因可以导入而承诺兼容；前后端或仓库内消费者须同步调整。 |

高级预览扩展仍使用随包提供的浏览器模块与会话机制，不是任意第三方前端的稳定 REST 协议。当前 MapPreview.preview() 会打开浏览器并等待退出；PreviewSession.run() 同样拥有服务和浏览器的生命周期，close() 请求结束等待，run() 退出时释放服务。当前没有独立的 start/URL/close 嵌入契约，不建议应用访问私有 runner 或 socket 来模拟该接口。

## 查找和读取一张地图

先用 `examples/list_maps.py GAME_DIR` 列出最终 SID 和 side，再指定目标：

```sh
uv run --package berries python examples/inspect_map.py "D:/Games/Celeste" "Celeste/1-ForsakenCity" --side A
```

核心组合如下；其中 `level` 来自 `catalog.campaigns` 中某个 Campaign 的 `levels`：

```python
from berries import GameInstallation, LevelSide, classify_map_entities
from berries.entities.config import load_default_entity_rules
from berries.game.map_data import load_map_data

game = GameInstallation(game_dir)
catalog = game.load_catalog()
map_file = level[LevelSide.A]
data = load_map_data(map_file)
rules = load_default_entity_rules()
for entity in classify_map_entities(data, rule_set=rules):
    print(entity.room, entity.name, entity.entity_id, entity.kind)
```

`Map` 表示绑定读取来源的具体 `.bin` 文件；`VanillaMap` 从原版 Content 读取，`ModMap` 持有所属 `InstalledMod`，可读取目录或 ZIP。扫描后的单个 Mod 也可通过 `ModMap(file_path, mod)` 绑定其 `map_files` 中的文件，不必加载完整目录。`Level` 将一至三个 Map 组装为 A/B/C 面并提供最终 SID；`Campaign` 将 Level 按地图集组织。只有读取所选地图时才解析其二进制内容。

文件路径推导的 `local_` 身份只是候选，不应替代 Level 的最终 SID。原版 SID 有 `Celeste/` 前缀，孤立的 `-B` 文件也不一定代表另一关卡的 B 面。分类输出只包含规则明确匹配的实体；没有输出不等于地图没有收集品，也不等于未知实体已获确认。

需要检查规则覆盖而不是只统计已分类实体时，使用全图解释入口：

```python
from berries.entities.classification import explain_map_entities

for item in explain_map_entities(data, rule_set=rules):
    print(item.room, item.element.name, item.status, item.rule)
```

`matched` 表示命中非空类别，`excluded` 表示规则明确排除，`unmatched` 表示没有命中规则。解释遍历所有房间的 entities，包含没有编辑器 ID 的实体；不将 triggers 当作实体。结果借用原始 MapElement 与规则对象，不复制内部属性；地图文件身份由调用方持有，房间与元素可定位该文件中的来源。

`MapElement.attrs` 和 `ClassifiedEntity.attrs` 通过 `Mapping` 查询。构造这些数据类可以传入普通字典。需要修改属性做自己的分析时，可用 `dict(entity.attrs)` 取得可编辑副本。

## 读写和编辑地图 BIN

`berries.game.map_data.MapData` 持有完整的地图树。用 `MapData.from_bin(data)`／`data.to_bin()` 处理内存字节，用 `MapData.read(source)`／`data.write(target)` 处理路径或二进制流。编辑树可以用 `dataclasses.replace()` 构造新的 `MapElement`。`children` 按 `Sequence[MapElement]` 使用，解码结果中的非空子序列直接使用列表。合并子节点时可用 `[*old.children, *new.children]` 按顺序构造新列表。完整编码重新生成字符串表和属性的二进制表示，保留节点顺序、属性的领域值及未知节点。浮点按 BinaryPacker 的 binary32 写出。

用 `MapData.transform(visitor)` 编辑深层节点。回调先收到子节点，再收到带有更新后子节点的父节点，同级按照原顺序访问。第二个参数是从根到父节点的原始祖先。返回替换节点、原样返回收到的节点，或返回 `None` 删除当前节点。新增成员可以放进父节点的新 `children`，本轮跳过新添节点。未改动的分支继续共享原对象，回调应将节点、属性和子节点序列视作只读。也可以用 `MapElement.transform()` 处理单个子树，它允许返回 `None`，而完整地图必须保留根节点。

```python
from dataclasses import replace

from berries.game.map_data import MapData, MapElement


def edit(element: MapElement, parents: tuple[MapElement, ...]) -> MapElement | None:
    if not any(
        parent.name == 'level' and parent.attrs.get('name') == 'bridge' for parent in parents
    ):
        return element
    if element.name == 'exampleHelper/oldEntity':
        return None
    if element.name == 'node' and parents[-1].name == 'exampleHelper/platform':
        return replace(element, attrs={**element.attrs, 'x': 128})
    if element.name == 'triggers':
        trigger = MapElement('exampleHelper/trigger', {'x': 32, 'y': 24}, ())
        return replace(element, children=(*element.children, trigger))
    return element


MapData.read(source).transform(edit).write(target)
```

只改部分房间时，可以打开 `BinMapFile`。打开时将 BIN 字节读入内存，先解码文件头和字符串表。首次访问 `rooms` 时扫描全部房间的结构和房名并建立索引。遍历按当前顺序返回房名字符串。进入房间索引的 `level` 节点必须有字符串类型的 `name`。下标读取、`values()` 和 `items()` 按需解码房间。

读取时按 BIN 中的原始房名比较，重复时默认保留第一条。`MapData.from_bin()`／`read()`、`BinMapFile.open()` 和地图加载函数都接受 `on_conflicts(old, new)`。每次冲突依文件顺序传入当前保留的节点和新节点，回调须返回同名的 `level` 元素，结果保留第一条的编排位置。`BinMapFile` 在首次建立房间索引时调用冲突回调，仅解码参与合并的房间。写出会移除已消歧的条目，显式新增或改名造成的重名会报错。

```python
from berries.game.map_data import MapElement
from berries.game.map_data.binary import BinMapFile

with BinMapFile.open(source) as map_file:
    rooms = map_file.rooms
    rooms.rename('bridge', 'old-bridge')
    added = rooms.insert_before('old-bridge', MapElement('level', {'name': 'new-room'}, ()))
    rooms.move('old-bridge', before=added)
    map_file.write(target)
```

`rooms[name] = room` 替换现有房间或把新房间追加到末尾，键须与节点的 `name` 完全一致。`rooms.insert_before(anchor, room)` 按现有房名指定位置并返回新房名。`rooms.rename(old, new)` 保留原位置，同时修改映射键和节点的 `name`，其他节点内的房间引用由调用方处理。旧名不存在时抛出 `KeyError`，新名已用于其他房间时抛出 `BadMapBin`。`del rooms[name]` 删除指定房间，`rooms.clear()` 删除全部房间，`rooms.move(name)` 移到末尾。

写出按新顺序拼接房间，原样复制未改动的区段，保留原字符串表索引。写出要求文件是完整的 BinaryPacker 地图，尾随数据会在写入目标前报错。`MapData.write()` 和 `BinMapFile.write()` 都在生成输出后直接覆盖目标文件。需要原子替换时由调用方安排。借用流从当前位置读取或写入，由调用方负责关闭。写入调用一次并忽略底层返回的写入计数，底层异常原样传播。退出上下文释放快照，待写修改只有显式调用 `write()` 才会写出。`read_meta()` 读取第一个根级 `meta` 子树，`read()` 返回包含待写修改的完整 `MapData`。

编辑元数据前，参见 [Everest 地图元数据](map-metadata.md) 中的 BIN／外部 YAML 字段对照、面别作用域和覆写规则。

## 编辑 Dialog 原文

`berries.game.dialog.compose()` 接受字符串或文本流，返回可直接编辑的 `Document`。文本流从当前位置读取，由调用方关闭。`body` 保留定义顺序、重复键及原拼写。每个 `Entry` 持有定义前的注释和空行，以及赋值首行和续行。正文内部的注释和空行随条目移动，最后一个条目之后的内容留在 `footer`。`language`、`font` 等设置使用同一种节点，在数据读取和语义改名时按特殊键处理。

```python
from pathlib import Path

from berries.game import dialog

path = Path('English.txt')
document = dialog.compose(path.read_text(encoding='utf-8-sig'))
dialog.rename(document, 'MAP_TITLE', 'MAP_DISPLAY_NAME')
document.body.append(
    dialog.Entry(
        'MAP_HINT',
        [dialog.ValueLine(' Follow ', dialog.ref('MAP_DISPLAY_NAME'), dialog.cmd('n'))],
    )
)
Path('English.edited.txt').write_text(dialog.serialize(document), encoding='utf-8', newline='')
```

`serialize()` 保留节点中的空白、注释、控制命令拼法和末尾空行，统一用 LF 拼接。编码和 BOM 交给文件 I/O。花括号命令使用 `Command`，方括号头像语法使用 `PortraitDisplay`，例如 `dialog.PortraitDisplay('madeline ', dialog.ref('FACE'))`。两种节点都可以包含引用。`rename()` 和 `rename_many()` 支持原地修改 `Document` 或 `Dialog` 的定义与引用。批量替换接收 `CaseFoldDict` 或 `FrozenCaseFoldDict`，全部按修改前的名称匹配，目标键冲突时按数据映射的原迭代顺序以后者为准。直接改 `entry.key` 只改定义。

只提取数据时使用 `loads()` 或 `load()`，它们和 `load_dir()` 都接受 `mode`。`'raw'` 保留值行空白、续行缩进及空首行。`'normalized'` 处理空白、头像简写、转义和隐式换页。`'resolved'` 再展开引用，缺失引用和循环回边使用 `[XXX]`。默认的 `'cleaned'` 最后清除控制命令，`{n}` 输出 LF，`{break}` 输出 FF。若需要与 Everest 的 `Language.Cleaned` 一样把两者都表示为 LF，可在 `'resolved'` 后显式传 `newpage='\n'`。键匹配沿用 `casefold()`，部分 Unicode 键与 .NET `OrdinalIgnoreCase` 有差异。

多目录读取先合并原始或规范化后的定义，再展开引用。这样引用可以找到其他来源的定义，并使用最终覆盖值。`normalize()`、`resolve()` 和 `clean()` 各自处理一个字符串，对应的 `_all` 函数原地处理一个语言映射。

`load_dir()` 和 `merge()` 返回可变的 `Catalog`，其中每种语言是一个 `Dialog`。冻结快照使用 `FrozenCatalog`，其中每种语言是一个 `FrozenDialog`。

读取接口收到未知的 `mode` 时会在读取前抛出 `ValueError`。引用解析沿用 `[XXX]` 截断循环。循环的展开结果可能随起点和遍历顺序变化，单字符串的 `resolve()` 与逐键的 `resolve_all()` 可能得到不同结果。

只写定义映射时用 `dumps(data)` 或 `dump(data, stream)`。默认保留值文本且不额外追加末尾换行。可显式指定续行缩进、分隔符、输出键拼写和排序。要在 Raw 或 Normalized 数据中统一头像的书写形式，可指定 `portrait='display'` 或 `portrait='command'`。可能改变语义的转换保留原拼法。

```python
from berries.game import dialog

merged = dialog.merge(dialog.load_dir(directory, mode='normalized') for directory in directories)
for entries in merged.values():
    dialog.resolve_all(entries)
    dialog.clean_all(entries)
```

## 查询和编辑存档

```python
from berries.game.levels import LevelSide
from berries.game.saves import operations

directory = game.saves()
for slot in directory.slots.iter(filter_empty=True):
    print(slot.number)

slot = directory.slots[0]
save = slot.main()
try:
    backup = slot.backup()
except FileNotFoundError:
    backup = None
if backup is not None:
    operations.restore_mod_progress(save, backup)

progress_level = save.flat_levels.get(level.sid)
stats = None if progress_level is None else progress_level.maps[LevelSide.A]
active = operations.is_in_progress(save, level.sid, LevelSide.A)
```

`game.saves()` 和 `SavesDir.from_game_dir(game_dir)` 按平台及 `EVEREST_SAVEPATH` 定位活动保存目录；普通 `SavesDir(saves_dir)` 直接接受保存目录。槽位只定位文件，`main()`、`backup()` 和 `mod(SaveType)` 各自一次性读取，不自动加载伴随文件或恢复。数据只保存在内存，读取或编辑均不自动写回。

单文件可以直接读路径或二进制流。XML 存档从文件内容识别编码，YAML 存档默认识别 UTF-8 和带 BOM 的 UTF-16，也可在 `read()` 中指定 `encoding`。XML 和 YAML 的 `read()` 都接受已解码的文本流。已有文本时用 `fromstring()`，已有字节时用 `frombytes()`，后者可显式指定 `encoding`。下面的编辑对比不需要了解 XML 或 YAML：

```python
from berries.game.saves.files.main import MainSave

save = MainSave.read('0.celeste')
before = save.tostring()
save.deaths += 1
after = save.tostring()
show_diff(before, after)
# 确认后再显式写出；也可以保存到其他路径。
save.write('edited.celeste')
```

`write()` 接受路径或文本流，XML 存档也可写入二进制流。XML 写路径或二进制流时默认使用 UTF-8，显式传入 `encoding` 时生成匹配的 XML 声明。写入带编码的文本流时使用流自身的编码和换行设置。返回值是目标实际写入的字符数或字节数。借用流不会自动定位、截断、刷新或关闭。只需内容时可调用 `tostring()` 或 `tobytes(encoding)`。备份、原子替换、并发检查和 diff 展示由调用方安排。

Mod 备份及附加数据使用各自类型：

```python
from berries.game.saves.files.mod_backup import ModBackupSave
from berries.game.saves.files.enders_blender import EndersBlenderSave
from berries.game.saves.rooms import room_key

backup = ModBackupSave.read('0-modsavedata.celeste')
for campaign in backup.mods.campaigns.values():
    for level in campaign.levels.values():
        for side, progress in zip(LevelSide, level.maps, strict=False):
            if progress is not None:
                print(level.sid, side, progress.deaths)

blender = slot.mod(EndersBlenderSave)
first_clear = blender.first_clear.get(room_key(level.sid, LevelSide.A))
last_saved = blender.last_saved.get(room_key(level.sid, LevelSide.A))
```

Ender's Blender 的 `first_clear` 与 `last_saved` 为并列的普通字典，不把初见数据作为整个文件的默认查询。按 SID 和 side 查询时先通过 `room_key` 显式编码 Mod 的协议键，再调用字典接口；全量遍历保留原协议键，因为 `_B/_C` 后缀可能与 A-side SID 歧义。Collab 会话通过 `slot.mod(CollabUtils2Save).sessions` 按 SID 查询，首次访问成员的 `.session` 才解析嵌套 XML。

自定义 `ModSave` 用 `ClassVar[str]` 声明 `mod_name`。可配合 `XmlFile`、`YamlFile` 和通用的 `TextDocIOMixin`，也可以直接实现接收路径的 `read()`。`slot.mod()` 和具体格式的 `read()` 都能检查必选参数、参数类型和关键字拼写，并推导出具体存档类型。

```python
from typing import ClassVar, Self

from berries.game.saves import SaveSlot
from berries.game.saves.files import ModSave
from berries.text_doc_io import TextDocIOMixin


class ExampleSave(TextDocIOMixin, ModSave):
    mod_name: ClassVar[str] = 'Example'

    def __init__(self, text: str) -> None:
        self.text = text

    @classmethod
    def fromstring(cls, data: str, /, prefix: str, *, uppercase: bool) -> Self:
        return cls(prefix + (data.upper() if uppercase else data))

    def tostring(self) -> str:
        return self.text


slot = SaveSlot('Saves', 0)
save = slot.mod(ExampleSave, 'room: ', uppercase=True)  # 推导为 ExampleSave

# 以下调用会被类型检查器拒绝。
# slot.mod(ExampleSave, 'room: ')                         # 缺少 uppercase
# slot.mod(ExampleSave, 'room: ', uppercase='yes')        # uppercase 应为 bool
# slot.mod(ExampleSave, 'room: ', uppercase=True, upper_case=True)  # 未知关键字
```

以前基类声明了只接收 `data` 的抽象 `fromstring()`，类型检查器会拒绝子类新增必选的 `prefix` 或 `uppercase`。现在读取入口根据具体格式的 `fromstring()` 推导参数，必选参数可以直接写进解析签名。

### 原版 ID、最佳成绩与检查点

`LevelSide.A/B/C` 是值为 `0/1/2` 的 `IntEnum`。读取地图时使用 `level[side]`，读取存档进度时使用 `progress_level.maps[side]`；整数和枚举均表示相同的序列位置。需要 A/B/C 字符时用 `side.name`，从字符解析用 `LevelSide['B']`；`LevelSide(1)` 从数字位置得到 B。不要用 side 的真假判断其存在性，因为 A 的值为零；可选 side 应使用 `is None` 判断。Pist 的记录和配置按 A/B/C 文本保存。

无 SID 的原版进度使用包内 `VANILLA_SIDS` tuple；数字 ID 是原版固定的 `0–10` AreaData 列表索引，而不是章节号，不提供自定义映射参数。已有 SID 优先；数字身份解析只用于原版 `Areas` 和旧 `CurrentSession`，不套用到 Mod 区域或安全会话，也不向文件补写 SID。未知 ID 保留未解释原文，负数及其他非法 ID 报错。

```python
save = MainSave.read('0.celeste')
level = save.flat_levels.get('Celeste/1-ForsakenCity')
progress = None if level is None else level.maps[LevelSide.A]
if progress is not None:
    print(progress.bests, progress.checkpoints)
```

最佳时间仅在正 ticks 时存在；最佳死亡／冲刺数由 `SingleRunCompleted` 标识，零死亡不是缺失。成绩、检查点和草莓分别按需解释，不要求先有累计统计。模型只覆盖已支持的存档字段，未知扩展继续保留。完整集合、复制和业务联动契约见 [Saves 领域对象与集合 API](saves-domain-api.md)。

## 构造与解析时长

`Duration` 保存精确的有符号 `Fraction` 秒数；直接构造只接受该内部表示，`Duration()` 是零值。`from_seconds()` 接受 Fraction 的数值或字符串转换参数，`from_units()` 以关键字参数累加各时间单位：

```python
from fractions import Fraction

from berries.game.duration import GAME_TIMER_FORMAT, Duration

value = Duration.from_units(hours=1, minutes=30, milliseconds=250)
exact = Duration.from_units(subseconds=Fraction(1, 3), nanoseconds=1)
parsed = Duration.from_format('1:30:00.250', GAME_TIMER_FORMAT)
assert parsed == value
```

可用单位是 `hours`、`minutes`、`seconds`、`subseconds`、`milliseconds`、`microseconds` 和 `nanoseconds`；全部可以省略，也可为负数或超出通常分量范围，重叠单位直接相加。输入浮点数时保留其二进制精确值，不做十进制猜测；需要精确十进制时可用 `Fraction('0.1')`。计时帧仍通过 `from_timer_frames()` 构造。

`from_format(text, spec)` 与 `format(value, spec)` 共用格式语法，空 spec 使用 `GAME_TIMER_FORMAT`。解析要求文本为该格式的规范输出：补零宽度、字面量、符号位置及可选分支均须一致；不自动剥离空白，也不接受额外尾随内容。支持累计单位 `%Qh/%Qm/%Qs`、分量 `%H/%M/%S`、无补零分量 `%-H/%-M/%-S`、`%f/%3f` 等小数精度、可选分支与转义。缺少的分量按零处理，`%H` 只解释一天内的小时，不恢复原来的天数；小数只恢复文本表示的精度，不补回被截掉的数据，显示产生的负零解析为零。

重复或重叠字段必须一致；如 `123` 对 `%-M%-S` 可以解释成 1 分 23 秒或 12 分 3 秒，解析会抛出 `ValueError` 而非任取一种。无数字指令、非法格式、范围越界及不匹配的文本同样抛出 `ValueError`。

这是规范表示解析器，不是宽容的人类输入解析器。`str()` 默认只展示毫秒，`from_format(str(value), '')` 无法恢复更细精度，不应当作持久化编解码；需要无损保存时使用精确 `total_seconds`、Pydantic 序列化或明确的协议单位。`from_seconds('0.1')` 和 `from_units(milliseconds=100)` 表示精确十分之一秒；`from_seconds(0.1)` 则保留浮点的二进制值，可能无法精确转换为整 tick。

分量均取绝对值；符号保留在 `total_seconds` 中，格式输出只在首个选中的数字前添加一次负号。以 `a = Duration.from_seconds('-83.456')`、`b = Duration.from_units(hours=27, minutes=4, seconds=5, milliseconds=250)` 为例：

| 属性／指令 | 含义 | a | b |
| --- | --- | --- | --- |
| `hours`／`%Qh` | 累计整小时，不按天截断 | 0 | 27 |
| `%H` | 一天内小时，补两位 | 00 | 03 |
| `minutes`／`%M` | 分钟余数；指令补两位 | 1／01 | 4／04 |
| `seconds`／`%S` | 秒余数；指令补两位 | 23／23 | 5／05 |
| `subseconds` | 精确的小数秒 | 57/125 | 1/4 |
| `milliseconds`／`%3f` | 截断后的毫秒分量；指令补三位 | 456 | 250 |

Duration 定位为值类型，优先组合而非通过继承改变语义。工厂可以构造请求的子类，但 dataclass 相等与排序区分具体类，算术返回基础 `Duration`；这些行为不构成完整的数值子类型承诺。

## 预览地图

```sh
uv run --package berries python examples/inspect_map.py "D:/Games/Celeste" "Celeste/1-ForsakenCity" --preview
```

```python
import asyncio

from berries import MapLayout, MapPreview

layout = MapLayout.from_bin_map(data, entity_rules=rules)
asyncio.run(MapPreview(map_file, layout, dialogs=catalog.dialogs).preview())
```

预览仅监听 loopback，关闭页面后结束等待并释放服务。已有异步应用应直接 `await preview.preview()`，不要嵌套 `asyncio.run()`。示例仅打开所选地图，没有注入跨地图导航集合。需要导航时，向 `MapPreview` 传入 `routable_maps`，并通过 `entity_rules`、`entrance_rules` 传入解释初始布局所用的同一组规则；后续目标读取会沿用它们，不会重新加载默认配置。`MapLayout.from_map()`、`from_path()` 和 `from_bin_map()` 均接受这两个参数；未显式传入时只加载对应的包内规则。路线编辑与个人统计不属于此公共预览能力。

## 选择规则来源

实体与入口规则的默认入口只加载包内规则，不发现用户配置、不应用本地覆盖；读取发生在实际调用时，而不是基础模块导入时：

```python
from berries.entities.config import load_default_entity_rules
from berries.map_entrances import load_default_map_entrance_rules

rules = load_default_entity_rules()
entrances = load_default_map_entrance_rules()
```

规则与分类的解析、校验、按值变换和显式层合并由 Berries 提供；文件位置、是否加载覆盖、缺失处理、写入、备份和恢复由应用决定。显式读取并合并一份实体覆盖：

```python
from pathlib import Path

from berries.entities.config import load_entity_rule_layer
from berries.entities.rules import EntityKindLayer, EntityRuleLayer, EntityRules

rules = EntityRules.from_layers(
    EntityKindLayer(kinds=rules.kinds),
    EntityRuleLayer(entities=rules.entities),
    load_entity_rule_layer(Path('overrides.toml')),
)
layout = MapLayout.from_bin_map(data, entity_rules=rules, entrance_rules=entrances)
```

显式指定但不存在的文件会报错；若应用希望缺失时跳过，应在调用前自行决定。上例的覆盖规则只能引用所选分类，例如只对 `Example/Berry` 的明确条件追加分类：

```toml
[entities."Example/Berry"]
rules = [{ kind = "moonberry", when = { moon = true } }]
```

入口规则也可显式读取并合并覆盖：

```python
from berries.map_entrances import load_map_entrance_rules

entrances = entrances.merged(load_map_entrance_rules(Path('entrance-overrides.toml')))
layout = MapLayout.from_bin_map(data, entity_rules=rules, entrance_rules=entrances)
```

示例脚本默认只使用包内规则，`--local-rules PATH` 显式增加一层实体覆盖；`--packaged-rules` 显式选择默认行为。`load_entity_rules(path, kinds_path=...)` 读取明确指定的一对文件，`parse_entity_rules(text, kinds=...)` 仅解析两份 TOML 文本；模型与匹配位于 `rules`，TOML 输出由 `serialization` 提供。`parse_map_entrance_rules(text)` 仅解析入口规则 TOML，`load_map_entrance_rules(path)` 读取显式文件。

Pist 的本地实体覆盖发现和保存由 `pist.entities.config.EntityConfigStore` 负责；共享发布和分类文件联动由 `pist.entities.maintenance.EntityRuleLibrary` 负责，审计数据库协调也留在应用中。`pist.map_entrances.load_map_entrance_rule_layers()` 合并包内入口规则和可选的 `.pist/map_entrances.toml`；本地文件缺失时跳过，无效时报告错误。这些存储策略不属于 Berries 的公共接口。包更新不保证旧的本地规则兼容；加载失败应让用户修正规则，而不是静默忽略。

## 错误、诊断与资源

`load_catalog()` 默认遇到扫描或原版 Dialog 读取错误会抛出异常。需要继续并保留部分结果时，显式传入 `on_scan_error` 与 `on_error` 回调：

```python
scan_errors = []
dialog_errors = []
catalog = game.load_catalog(on_scan_error=scan_errors.append, on_error=dialog_errors.append)
```

回调返回表示接受继续；回调抛出则中止。错误对象保留来源和原因，应用负责展示，不应丢弃列表后将部分结果描述为完整加载。`catalog.issues` 另行记录依赖、保留地图集身份和隐藏设置等已读取内容的领域问题，与读取错误不是同一来源。单图读取失败以 `ValueError` 报告，配置加载也可能失败；应在应用边界处理，避免把失败当成空地图。

`load_map_data()` 内部按上下文打开并关闭来源；借用地图文件条目时使用 `with map_file.open() as entry`，可在上下文内调用 `entry.read_bytes()`，退出时会关闭来源。GameInstallation 是只读访问入口，不代表返回对象递归不可变；目录结果代表本次加载，不自动跟踪文件变化，重新调用 `load_catalog()` 获取新的加载结果。
