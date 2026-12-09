# Everest 地图元数据

Everest 从地图旁的外部 YAML 和 BinaryPacker 地图树中读取元数据。Berries 提供完整地图树的读写接口。本页描述 Everest 怎样解释地图树与外部配置，供迁移或编辑时对照。

## 字段放在哪里

例如 `Maps/Pack/Chapter.bin` 的外部文件是 `Maps/Pack/Chapter.meta.yaml`。Everest 将它注册为地图虚拟路径加 `.meta` 的资源，并反序列化成 `MapMeta`。YAML 的根键是章节设置，`Modes` 的第 0、1、2 项依次对应 A、B、C 面。BIN 的 `meta` 是地图根的直接子元素，`mode`、`audiostate` 等是子元素，其标量字段放在对应元素的属性里。[外部文件查找](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/ModAsset.cs#L116-L138) · [BIN 字段解析](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L80-L137)

| 设置 | 外部 YAML | BIN |
| --- | --- | --- |
| `Interlude`、`Dreaming`、`IntroType` | 根键 | `meta` 属性 |
| `Inventory`、`HeartIsEnd`、`PoemID` | `Modes[i]` 中的键 | 当前面 `meta/mode` 的属性 |
| `Music`、`Ambience` | `Modes[i].AudioState` 中的键 | 当前面 `meta/mode/audiostate` 的属性 |
| `Mountain`、`CompleteScreen`、`LoadingVignetteText`、`LoadingVignetteScreen` | 根键，可包含嵌套结构 | 此版本的 `MapMeta.Parse()` 没有对应的读取分支 |

另外，章节 `meta/modes`（复数）是 `MapMeta.Parse()` 支持的按序号模式数组。它与负责更新当前面的 `meta/mode`（单数）是两个独立入口。只要用各面的 BIN 写自己的模式设置，通常应选单数 `mode`。子元素名称用小写，上表中的字段名是节点属性，例如 `HeartIsEnd`。[模式数组](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L121-L137) · [当前面模式与音频](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L327-L418)

对 `Mountain` 和开场／结算配置，迁移时保留外部 YAML。把 YAML 映射按同名键改作 BIN 节点不会让 Everest 读取它。未知 Helper 字段应保留原位置，除非已经核对该 Helper 实际读取的资源和作用域。Everest 的通用 YAML 反序列化器会忽略未匹配属性，Helper 仍可通过自己的接口读取它们。本机 Vanilla 迁移就是这个例子，基础章节信息和各面的模式、音频迁入 BIN，山体、开场、结算和 `VanillaHelper` 扩展仍留在各自的外部文件。[YAML 反序列化配置](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Helpers/YamlHelper.cs#L5-L10)

## 章节共享与各面覆盖

1. 建立地图的 `AreaData` 时，Everest 先设置默认值，再对发现的地图应用其外部 YAML。面别关联随后按已声明的模式 `Path` 或文件名规则组装。被收纳为另一章节 B/C 面的地图，其临时 `AreaData` 会被移除。章节级字段通常由最终的 A 面承担，外部 YAML 的 `Modes[i]` 可为各面提供设置。[外部 YAML 应用](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/AreaData.cs#L218-L299) · [面别关联](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/AreaData.cs#L333-L413)
2. 读 BIN 时，`ProcessMeta()` 查找第一个根级 `meta`。对 A 面，`MapMeta.ApplyTo()` 更新共享章节字段，并备份供之后恢复的入场、画面和 Core 状态字段。它可以转换整个 `Modes` 数组，转换结果中为空的槽位从原运行时数组补齐。在 `area.Meta` 中，有非空模式的 `Modes` 会整体替换原数组，不能按 YAML 与 BIN 的同名子字段做逐项深合并。[BIN 处理入口](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/MapData.cs#L163-L218) · [章节合并](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L198-L259)
3. 有 `meta/mode` 时，各面分别用 `MapMetaModeProperties.ApplyTo()` 更新自己的模式。这个调用将 `area.Meta.Modes[i]` 换成新解析的模式对象。已有运行时 `ModeProperties` 的音频、库存、`PoemID` 等字段各自有回退规则。直接读模式元数据对象的功能仍会看到新对象中的缺失值，例如晶心逻辑读取该面的 `HeartIsEnd`。B/C 面也只有走过 `meta/mode` 分支才会保存用于章节覆写的根 `MapMeta`。即使没有单独的模式字段，单独放置 `OverrideASideMeta=true` 仍需要一个 `mode` 子元素。[BIN 处理入口](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/MapData.cs#L186-L217) · [模式应用](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L384-L397) · [晶心读取](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/HeartGem.cs#L40-L72)
4. 建立 B/C 面 `Session` 时，`OverrideASideMeta()` 仅为非 `Celeste` LevelSet、已有该面根元数据且其中 `OverrideASideMeta=true` 的地图应用覆写。该版本的 `ApplyToForOverride()` 处理 `IntroType`、`Dreaming`、`ColorGrade`、`DarknessAlpha`、`BloomBase`、`BloomStrength` 和 `CoreMode`。`Interlude` 保持章节级。回到 A 面时，`Session` 构造器会尝试恢复 A 面的备份。`GetModeMeta()` 是另一条查询路径，例如检查点处理会在启用覆写时查询该面的元数据。[覆写条件](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/AreaData.cs#L577-L623) · [覆写字段](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L262-L282) · [Session 入口](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/Session.cs#L107-L120)

上述处理针对 Everest 的自制地图路径。`MapData._Process()` 对 `Celeste` LevelSet 直接返回原地图树。

## 缺失、显式值和对象替换

| 输入 | 效果 |
| --- | --- |
| 省略 `Interlude`、`IntroType` 或 `BloomBase` | 这些属性缺失时仍为 `null`。章节应用只写入非空值，有值时即使是 `Interlude: false` 或 `BloomBase: 0` 也会覆盖。 |
| 省略 `Dreaming` | **这个版本的例外。** 新建 `MapMeta` 的 `Dreaming` 初始化为 `false`，所以 YAML 或 BIN 的 `meta` 省略它仍可把先前的 `true` 改成 `false`。YAML `Dreaming: null` 则能使本次应用跳过该字段。后面若又应用一个省略了 `Dreaming` 的 BIN `meta`，仍会得到 `false`。 |
| `ColorGrade: ''` | 章节应用和按面覆写都会跳过空字符串。 |
| `PoemID: ''` | 当前面应用以 `null` 作为缺失值，空字符串可以覆盖原值，也会阻止 A/B 面缺失时自动生成默认 `PoemID`。 |
| 缺少 `AudioState` 或 `audiostate` | `mode.ApplyTo()` 更新已有模式时保留原音频对象。通过 `Convert()` 新建模式时使用默认音轨，这也包括外部 YAML `Modes[i]` 创建的模式。YAML `AudioState: null` 相当于没有对象。 |
| 提供 `AudioState` 或 `audiostate`，但只填一个音轨 | 创建新的音频对象，两个音轨一起替换。缺少的 `Music`／`Ambience` 留为 `null`，显式空字符串保留 `''`。这里描述的是音轨对象的值。 |

YAML 的 `null` 是反序列化值，各字段如何应用由其实现决定。BIN 的属性只支持布尔、整数、浮点数和字符串。Berries 的 `MapElement.attrs` 也采用这四类值。要表达 BIN 属性缺失，直接省略对应键。`mode` 和 `audiostate` 对象的缺失通过省略对应子元素表示。[章节字段默认值及应用](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L23-L178) · [模式与音频对象转换](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Meta/MapMeta.cs#L327-L418)

## 用 Berries 读取和写入

`MapData.read(path).root.child('meta')` 或 `BinMapFile.read_meta()` 返回第一个 `meta` 子树（如有）。用 `MapElement` 表达属性和子元素，把编辑后的子树装回完整 `MapData` 再调用 `write()`。例如，下面的 `meta` 可放进 B 面的 BIN，开启限字段覆写，显式将该面的 `HeartIsEnd` 设为 `false`，并给出完整的起始音频对象。

```python
from berries.game.map_data import MapElement

audio = MapElement('audiostate', {'Music': 'event:/music/example', 'Ambience': ''}, ())
mode = MapElement('mode', {'Inventory': 'Default', 'HeartIsEnd': False}, (audio,))
meta = MapElement('meta', {'OverrideASideMeta': True, 'IntroType': 'WakeUp'}, (mode,))
```

## 验证版本与范围

源码对照固定在 Everest `790e3a5`。独立探针另用本机稳定版 `6722-ultra-69d6e-stable` 的 `Celeste.dll` 运行。用 Berries 构造最小 BIN，再调用安装版 `BinaryPacker.FromBinary`、`MapMeta`、`MapMetaModeProperties` 和 `YamlHelper.Deserializer`。直接对照 `ApplyTo()` 与 `ApplyToForOverride()`，确认省略 `Dreaming`、显式 YAML `null`、空 `ColorGrade`、零 `BloomBase`、空 `PoemID`、缺少音频对象与缺少单轨的效果，以及 `Interlude` 在章节应用和按面覆写中的区别。面别关联、加载阶段和 Helper 字段来源按源码及本机 Vanilla 迁移记录核对。探针未启动游戏或重跑 TAS。
