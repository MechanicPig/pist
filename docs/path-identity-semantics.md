# 路径与标识符比较语义

Pist 同时处理宿主文件系统路径、ZIP 内的 Everest 虚拟资源路径，以及 SID、Dialog key 等字符串标识。它们不能共享一套“先规范化再比较”的默认规则：分隔符、大小写和扩展名是否有语义，取决于最终消费它们的实现。

每次新增或修改路径、路径衍生字符串（扩展名、SID、Dialog key、Collab ID 等）的比较、去重、索引或解析时，先回答：

1. 它是物理文件系统位置、虚拟资源路径，还是普通标识字符串？
2. 此处是在判断身份，还是只做展示排序、模糊筛选？
3. 外部实现或平台对分隔符、大小写、`.` / `..` 和扩展名的规则是什么？
4. Pist 是否有意偏离该规则？若有，偏离范围和原因是什么？

不要把 `Path`、`PurePosixPath`、`casefold()` 或 `suffix` 的便利行为误当成协议本身。

## 当前约定与证据

| 对象 | 结论 | 证据 |
| --- | --- | --- |
| 本地游戏、Mod、设置和数据路径 | 使用 `Path`；身份遵循宿主文件系统。 | Python `pathlib`；Everest 使用宿主路径 API。 |
| 目录内容条目的相对定位路径 | 使用宿主平台的 `Path`，通过 `path.relative_to(root)` 取得相对路径。 | Python `pathlib`；Everest 使用宿主路径 API。 |
| ZIP 条目的虚拟定位路径 | 接纳规范的 `PurePosixPath`，索引另存原始名称和 `ZipInfo`；非规范条目先提示再忽略，不能由 pathlib 静默折叠。 | ZIP 格式；`Everest.Content.cs`、`.NET ZipArchive.GetEntry`。 |
| 跨容器的词法路径 | `CompositePath` 显式保存容器位置和内部相对路径。每一层各自比较和哈希，展示字符串不能充当身份键。 | Berries 文件系统接口约定。 |
| Everest 虚拟资源路径 | 使用 `ContentPath` 保留精确大小写，反斜杠转为 `/`；Pist 明确不支持连续斜杠等非规范身份。 | `Everest.Content.cs`；下文的产品支持边界。 |
| SID、Collab ID、LevelSet、大厅关联 | 是标识字符串；精确且区分大小写。 | `CollabUtils2/LobbyHelper.cs`。 |
| SID 到 LevelSet 的归属 | 非空 SID 取最后一个 `/` 之前的原始文本；没有 `/` 时归属为空字符串。不按宿主路径规范化。 | Everest `Patches/AreaData.cs` 的 `LevelSet` getter。 |
| 原版存档数字 Area ID | 是 `AreaData` 固定列表的 `0–10` 索引，不是显示章节号；按包内 `VANILLA_SIDS` tuple 解析为 SID，不提供自定义映射，已存 SID 优先。主文件原版章节写出要求完整固定顺序，并派生正确的数字 ID；旧会话按确切原版 SID 编码 ID，安全会话保证 SID 且置于保留的 ID 属性之后。不得将 Mod 区域的同号 ID 套用原版规则，也不凭 `Celeste/` 前缀推断原版身份。 | Celeste `AreaStats.cs`、`AreaKey.cs`、`AreaData.Load`；Everest `Patches/AreaData.cs` 原版 SID 初始化及 `Patches/AreaKey.cs` 的 SID setter。 |
| Level side | 内部 `LevelSide` 是值为 0/1/2 的 `IntEnum`，对应 A/B/C 序列位置；外部 A/B/C 文本通过 `.name` 和按名称查询显式转换，不依赖 `str(side)`。Pist 记录与大厅配置保持文本存储，不接受原始数字代替文本；游戏 XML 的 Normal/BSide/CSide 使用独立映射。 | Celeste `AreaMode` 顺序及存档 `Modes` 数组；项目 `game.levels`、存档 codecs 与 Pist 边界模型。 |
| Mod metadata 与 dependency 名称 | 是 Everest 身份；精确且区分大小写。 | `Everest.Loader.cs`。 |
| Mod 启停名单 | 区分大小写的文件名字符串，ZIP 含扩展名，目录只用末段；不按宿主路径或模块名比较。 | Everest `Everest.Loader.cs` 的 `ShouldLoadFile` 与 `LoadAuto`。 |
| `dialog_key` | 是由 SID 等文本派生的查询键，不是 SID 或资源路径。 | Everest `Extensions.DialogKeyify`。 |
| Dialog 语言文件名 | `Dialog/` 与 `.txt` 精确匹配；完整语言文件名大小写不敏感。 | Everest `Everest.Content.cs`、`Patches/Language.cs`。 |
| Dialog 查询 | 游戏使用 .NET `OrdinalIgnoreCase`，Pist 使用 Python `casefold()`；ASCII 大小写匹配一致，但部分 Unicode 键不同，不能宣称完全等价。 | Celeste `Language.cs`；Everest `patch_Dialog.cs`；下文的 Unicode 边界。 |
| UI 排序、显示筛选 | 可用 `casefold()`；不得复用为身份匹配。 | Pist 的展示策略。 |
| CommunalHelper 宝石存档键 | 原始 `SID/房间名/index` 字符串，不含 side；Pist 按精确字符串参与显式范围操作，不规范化路径。没有模拟 .NET InvariantCulture 的排序与全部 Unicode 等价，文化比较碰撞由调用方处理。 | CommunalHelper `CustomSummitGem`、SaveData／Session 的 SortedSet；范围与限制见[收集品联动](saves-collectible-linkage.md)。 |

### 本地文件系统路径

- 用 `Path` 定位、拼接、打开和遍历；不要手工替换分隔符。
- 目录根是原生 `Path`，保留宿主的读写和拼接语义。游戏读取入口用 `ContentPath` 校验外部虚拟路径，再与根目录拼接；不要直接拼接未经校验的外部字符串。
- 不以 `casefold()` 推断物理路径相同；需要比较两个已存在文件时使用 `Path.samefile()`。

存档槽位的独立 Mod 会话按 Everest 默认的 `<编号>-modsession-<模块名>.celeste` 定位，调试槽位用 `debug` 代替编号。[模块名](domain-concepts.md#mod-与模块)取自 `Metadata.Name`。`SaveSlot.mod_session_paths()` 只在 Saves 目录直接发现对应文件，使用宿主 `Path.match()` 的大小写规则，返回原始模块名到实际文件路径的映射，保留模块名的大小写。

文件组整组替换时，目标旧路径是否仍被使用按宿主 Path 相等语义判断，不能仅按原始名称字典做差集，否则 Windows 上仅大小写不同的旧文件可能被误当残留而删除。同编号目录别名的自转移通过 `Path.samefile()` 比较已存在目录后拒绝，不增加并发锁或承诺竞态安全。依据见 Everest `Mod/Module/EverestModule.cs` 的 ReadSession／WriteSession 默认文件路径，以及 `Patches/SaveData.cs` 的 GetFilename debug 映射。自定义会话文件位置的模块不在默认发现约定中。

### Everest 虚拟资源路径

- Everest 将反斜杠规范为 `/`，随后以默认 `Dictionary<string, ModAsset>` 查表。
- Berries 的 `ContentPath` 定义在 `game.content`。它继承 `PurePosixPath`，在构造前拒绝空段、`.`、`..`、绝对路径和盘符形式，避免 pathlib 静默折叠身份；不支持连续斜杠的地图读取漂移。ZIP 的虚拟定位使用 `PurePosixPath`，目录条目使用宿主 `Path`。
- `Map` 的具体类型 `VanillaMap`、`ModMap` 分别绑定 Content 目录或 Mod 来源。`ModMap.mod` 始终为 Mod `LocalMod`，读取始终使用声明路径及其所属来源。`Campaign.uses_mod()` 和 `CampaignCatalog.mod_for()` 按 `LocalMod` 的宿主路径相等性识别 Mod，同一虚拟路径的覆盖前后来源仍可分别查询。外部地图路径通过 `MapFilePath` 校验，不增加跨来源重定向或真实文件系统回退。
- 官图 `Content`、目录 Mod 和 ZIP Mod 使用同一个地图发现入口。它通过 `find_exact_child()` 匹配实际拼写为 `Maps` 的根级目录，用 `walk()` 剪枝点前缀隐藏目录，仅收集非隐藏的小写 `.bin` 文件。每个目录只计算一次相对于内容根的路径。目录枚举失败默认抛出异常；Mod 扫描器按 `MAPS` 阶段报告，回调返回后继续遍历可访问的其他目录。

`ContentPath` 是 Everest 虚拟路径的受支持子集，不是完整资源表或游戏读取行为的模拟器。外部边界必须传入原始字符串检查；若调用方先构造 `PurePath`，重复分隔符或点段可能已经丢失，之后无法恢复或识别。大小写保持精确，不做 Unicode 归一化。

正常从目录树创建的 ZIP（条目名相对于 Mod 根目录，分隔符单一且无空段、`.`／`..`、有根路径或盘符）不会触发这些路径规范化与读取漂移的不一致。原始名称索引同时避免反斜杠条目的平台差异；有效目录末尾的单个 `/` 正常支持。这里仅说明路径定位边界，不承诺所有游戏行为或任意 Unicode Dialog 查询都完全兼容；手工构造或异常打包得到的非规范条目按下文处理。

#### 隐藏资源

加载层与 Everest 一样静默忽略 Mod 内名称以 `.` 开头的文件和目录（包括其后代），不发提示或警告；目录 Mod 和 ZIP Mod 采用相同规则。这里指名称前缀，不是 Windows 的 Hidden 文件属性。Mod 根目录本身即使以 `.` 开头也仍加载。通用文件系统不隐藏这些成员，过滤发生在资源加载时；地图发现从遍历中剪除隐藏目录，隐藏 Dialog 文件也不参与加载。

已处于隐藏目录或本身为隐藏文件的 ZIP 条目，即使还带连续斜杠等不支持的形式，也静默忽略。精确的 `.`、`..` 段仍按下文单独发 info，不与 `.hidden` 名称混为一谈。证据：Everest `Everest.Content.cs` 的目录 `Crawl`（约 198 行，明确排除 Mod 根目录）与 `TryAdd`（约 558 行）。

#### ZIP 原始条目索引与忽略策略

`ZipFileSystem` 默认按原始名称匹配，完全同名的成员取 ZIP 中央目录中的最后一项。游戏内容层通过 `content.open_fs()` 和 `content.open_zip_root()` 固定以下配置。

| 配置 | 默认值 | Everest 内容读取 | 作用 |
| --- | --- | --- | --- |
| `keep_last` | `True` | `False` | 原始名称完全相同时，分别取最后一项或第一项。 |
| `normalize_seps` | `False` | `True` | 将成员名中的反斜杠转换为 `/`。不同拼写映射到同一路径时使用最后注册的拼写，保留该路径首次出现的位置。 |
| `reject_drive_prefix` | `False` | `True` | 跳过以 ASCII 字母和冒号开头的成员名。 |

传入 `members=` 时，映射直接指定每个别名对应的 `ZipInfo`。构造视图时按上述路径规则处理别名并保留快照。通过 `members` 或 `invalid_paths` 访问完整索引时，分别得到按首次出现顺序排列的只读成员映射和被跳过的原始名称。

`ZipPath` 按所属 `ZipFileSystem` 实例及区分大小写的内部 POSIX 路径比较和哈希。同一个 ZIP 可以构建不同的成员视图，各视图中的路径分别比较。`str(path)` 返回归档内的相对路径，根路径为 `.`。`repr(path)` 同时显示所属文件系统。同一视图内，`path.relative_to(root)` 返回 `PurePosixPath`，相对于根的查询直接复用内部路径。两个不同视图的 `ZipPath` 不能互求相对路径。

`path.as_composite()` 保留打开 ZIP 时的宿主路径和当前成员名。传入宿主 `Path` 或 `PurePath` 时，`path.relative_to(base)` 只对归档位置求相对路径，返回 `CompositePath`。不会自动把相对归档名转成绝对路径。匿名归档缺少宿主位置，以上两个操作抛出 `ValueError`，内部相对路径仍然可用。

`CompositePath(outer, inner)` 的 `outer` 可以是 `PurePath` 或另一个组合路径，`inner` 必须是无锚点且不含 `..` 的 `PurePath`。相对路径运算保留沿途跨过的容器边界，同一层内的结果是该层的普通路径。容器根的名称取自容器本身，`parent` 指向容器所在目录。组合路径不保存文件句柄或成员选择策略，不同视图可以产生相等的组合路径。普通目录名也可以以 `!` 结尾，因此不能从展示字符串中的 `!/` 反推边界。

`filesystem.location(path)` 提取可在读取结束后使用的词法位置。原生路径保留宿主路径规则，有宿主路径的 ZIP 保留归档边界，匿名 ZIP 使用完整的内部 `PurePosixPath`。其他 `ReadablePath` 只保证提供 `name`，以该名称构造 `PurePosixPath`。Dialog 在失败时提取目录位置，文件错误再附加实际文件名。Mod 扫描器使用打开 Mod 时的路径标识来源，并在报告中保留相对 Mod 根目录的资源名。

`ZipPath` 的 `glob()` 按路径对象的分段处理 `PureWindowsPath` 模式，字符串中的反斜杠保持为原始 ZIP 名称字符。`filesystem.find_exact_child()` 也按原始 ZIP 名匹配单个子项。`game.content.find_exact_child()` 先检查虚拟名称，含反斜杠的多段路径不能作为单个子项。

ZIP 条目的文件和目录不互斥：`Maps/Pack.bin` 和 `Maps/Pack.bin/A.bin` 可以同时存在。同一路径的 `is_file()` 与 `is_dir()` 可同时为真；`iterdir()` 不重复列出路径，`walk()` 将其分别保留在 `dirnames` 和 `filenames` 中。显式目录和由后代文件推导的目录均受支持。

索引从 `infolist()` 取得 `orig_filename`，分别记录原始名称首次出现的 `ZipInfo` 与虚拟键最后注册的原始名称，读取按“虚拟键 → 最后注册的原始名称 → 该名称首次出现的 ZipInfo”定位，直接传给 `ZipFile.open/read()`。不使用 `NameToInfo` 决定最终内容：Python 在 Windows 读取条目时会将反斜杠改为 `/`，可能提前覆盖名称索引，而 POSIX 没有相同的转换。同名覆盖和文件／目录共存均正常处理，不额外告警。

首次查找已知文件时，可以直接从 `infolist()` 选出对应的 `ZipInfo`。普通 ZIP 按 `keep_last` 选择扫描方向，Everest 内容读取只记录目标虚拟路径对应的原始拼写。再次读取同一路径复用选中的成员。查找其他路径、首次查找未命中或需要目录枚举时，按需建立并复用完整索引。成员路径诊断仍基于完整索引。

`content.open_root()` 为目录返回 `Path`，为 ZIP 返回 `ZipPath`，并在上下文结束时关闭自己打开的归档。`content.open_zip_root(archive)` 借用调用方打开的标准库 `ZipFile`。通过 `root.fs.archive` 可访问共享归档，`root.fs.members[virtual_path]` 给出当前视图选中的 `ZipInfo`，`root.fs.invalid_paths` 保留路径诊断所需的原始拼写。`ZipFileSystem` 在需要目录查询时建立排序成员表，`walk()` 才为目标子树缓存直接子项，其他目录以及单文件读取无需建树。Pist 的 `catalog_fingerprint` 从本地 `Path.stat()` 或 `ZipInfo` 选取元数据，负责生成缓存签名及管理其版本。

| 原始条目路径 | Pist 处理 | 级别 |
| --- | --- | --- |
| 含精确的 `.` 或 `..` 路径段 | 忽略，与 Everest 的点前缀过滤结果一致 | info |
| 含连续分隔符（包括反斜杠转为 `/` 后形成的连续分隔符） | 明确告知不支持并忽略，不能折叠后当另一条普通路径处理 | warning |
| 绝对路径、盘符、NUL 等其他不支持的形式 | 忽略 | warning |

除已静默过滤的隐藏项外，若同时含点路径段和连续斜杠，以 warning 为准。有效目录条目的单个结尾 `/` 不是空路径段；多个结尾分隔符仍按连续斜杠处理。路径提示不走用于失败恢复的 `on_error`：Berries 通过 `on_path_notice(root, raw_path, severity, disabled)` 通知调用方，无回调时使用标准 logging；Pist 分别保存 `infos` 和 `warnings`，加载消息中保留显式级别及来源。

上述忽略策略是有意收敛，不宣称完全复刻 Everest。Everest 可以注册连续斜杠资源，但地图读取经过 `Path.GetDirectoryName(string)` 后可能漂移到另一资源；紧接 `Maps/` 的连续斜杠还会令 Filename 成为有根路径，`Path.Combine` 丢弃 Content 前缀，并可能回退到真实文件系统。Pist 不为这些边界情况引入自有路径实现、第二套地图来源或操作系统文件回退。

证据：Everest `790e3a5` 的 [Crawl](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Content.cs#L389)、[TryAdd](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Content.cs#L558)、[ZipModAsset](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/ModAsset.cs#L272) 与 [.NET GetEntry 契约](https://learn.microsoft.com/en-us/dotnet/api/system.io.compression.ziparchive.getentry?view=net-8.0)。原始名称选择和相关路径构造已在游戏自带的 .NET 8.0.15 上通过合成 ZIP 验证，不是启动合成 Mod 的完整游戏验证。

#### 真实 Mods 的索引开销验证（2026-10-20）

使用实际游戏目录 `D:/Program Files (x86)/Steam/steamapps/common/Celeste` 的 `pist maps browse` CLI 加载链路：解析实际命令、扫描真实 Mods、整合 Catalog、读取存档 0，并挂载真实 MapBrowserApp。反复 benchmark 使用相同的 Textual headless 120×45 首屏，并在计时后通过 F2 打开加载消息；另各用一次实际终端驱动确认首帧可显示。两者均隔离 `PIST_DATA_DIR` 和 `BERRIES_DATA_DIR`，每轮使用新的空本地数据目录，不写个人 SQLite、游戏、Mods 或存档，不执行网络请求。

为了只测原始索引的代价，前后使用同一份最终代码、相同的路径忽略与文件／目录共存规则。基线临时恢复旧式“由 ZipInfo.filename 建立文件／目录集合、用标准库 getinfo 按名称读取”，不建立原始名称映射；实验组使用新的原始索引。不是用整份历史 commit 与新代码混比。索引计时仅包围每个 ZIP 的惰性索引构建；不启用 profiler，避免将插桩开销计入结论。

样本包含 275 个 ZIP、258,753 个条目；112 个已启用的 Mod、172 个 Mod 地图文件，整合出 10 个可见地图集与 10 个隐藏地图集。前后各预热一轮，再按 ABBA 顺序交错测量，各 6 轮、每轮独立 Python 进程。操作系统文件缓存已经预热，不能称为冷磁盘启动。每轮 Mods 顶层文件时间／大小摘要与 Catalog 身份摘要均一致。

| 阶段（中位数） | 旧式名称读取 | 原始条目索引 | 差值 |
| --- | ---: | ---: | ---: |
| ZIP 索引构建合计（包含校验、排序） | 317.9 ms | 352.2 ms | +34.3 ms（约 10.8%） |
| 完整 Mod 扫描 | 1,345.4 ms | 1,392.4 ms | +47.0 ms |
| Catalog 整合 | 81.8 ms | 79.9 ms | −1.9 ms |
| UI 挂载与稳定等待 | 204.3 ms | 207.7 ms | +3.4 ms |
| CLI 加载至 headless 首屏稳定 | 1,896.4 ms | 1,907.8 ms | +11.4 ms（约 0.6%） |

完整加载样本范围分别为 1.802–1.927 s 和 1.881–2.312 s，后者保留了一轮较慢样本，没有剔除。分阶段中位数不能直接相加得到总时长中位数，也不能把 Catalog 或整体验证中的负差值解释成索引带来的加速。结论是：在该安装与热文件缓存条件下，索引自身增加约几十毫秒；总首屏差异小于样本波动，不能精确归因。实际终端两次首帧分别为 2.195 s 和 1.947 s，仅作真实驱动冒烟验证，不用于性能收益结论。

临时脚本：`.pist/scripts/benchmark_zip_index_browser_20261020.py`，参数为 `before|after`、唯一 run ID，可加 `--terminal` 使用真实终端首帧模式。完整样本结果由运行输出中的 `ZIP_INDEX_BENCH` JSON 记录，复测须保持 Mods、存档、设置、窗口尺寸及缓存条件一致。

#### 已知地图的 ZIP 单文件读取（2026-12-12）

在 Windows、CPython 3.15.2、热文件缓存下，从 57 个含地图的实际 Mod ZIP 中按成员数取中位、九成分位和最大的 Mod。每个 Mod 选大小最接近 64 KiB 的地图，交替运行完整索引基线和单文件查找各 20 次，比较从打开 ZIP 到读完地图的中位耗时。完整索引基线在同一构建中复现 `49ae471c` 的索引构造路径。所有样本选中的成员偏移及读取字节一致。

| ZIP | 成员数 | 普通 ZIP（ms） | Everest 内容读取（ms） |
| --- | ---: | ---: | ---: |
| ArchieCollab | 300 | 0.863 → 0.708 | 1.111 → 0.733 |
| SecretSanta2023 | 6,714 | 15.623 → 11.656 | 21.571 → 12.398 |
| StrawberryJam2021 | 27,797 | 80.277 → 62.557 | 107.003 → 65.085 |

以上只测单文件命中。地图浏览器首屏仍需要枚举目录和检查成员路径。复测脚本位于 `.pist/scripts/benchmark_zip_point_lookup_20261212.py`。

### SID 与 Collab 标识

- SID、Collab ID、LevelSet 不是本地路径；`PurePosixPath` 只可用于其结构拆分。
- CollabUtils2 的 `LobbyHelper.LoadCollabIDFile` 读取整个文件后调用 `Trim()`，保留内部换行，也能注册空字符串。Berries 对 `CollabUtils2CollabID.txt` 使用 `utf-8-sig` 和通用换行，去除首尾空白。空 ID 按缺失处理，内部 CRLF、CR 统一为 LF，多行保留为单个 ID。空 ID 和多行 ID 都产生警告，文件缺失不提示。
- CollabUtils2 以默认 `StartsWith` 与 `HashSet<string>` 匹配，故前缀、目录和相等比较均区分大小写。
- 证据：`CollabUtils2/LobbyHelper.cs` 的 `GetLobbyLevelSet`、`IsCollabLevelSet`、`GetLobbyForLevelSet`（约 61–83、88 行）。

### Mod 地图文件到分面的组装

- Everest 的 [AreaData.ParseName](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/AreaData.cs#L27-L70) 从文件名拆出可选编号、面别和名称。编号后的大写面别标记优先于末尾的面别后缀，`H` 等同于 `B`，`X` 等同于 `C`。例如 `1B-Map` 和 `1-Map-B` 都表示编号 1、名称 Map 的 B 面。单独的 `1-B` 则表示名称为 `1` 的 B 面。
- [分面匹配](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/AreaData.cs#L336-L369) 在相同 LevelSet 内比较数字编号与区分大小写的名称。Berries 使用覆盖后的地图集合，以精确的 `ContentPath` 目录、编号和名称分组。最终 SID 保留实际 A 面路径的拼写，例如 `1A-ForsakenSite`、`1B-ForsakenSite`、`1C-ForsakenSite` 共用以 `1A-ForsakenSite` 结尾的 SID，按 `LevelSide` 区分存档进度。
- Berries 的 `Level` 只容纳从 A 开始连续且唯一的面。遇到缺面或同一面有多份候选时保留已确定的连续部分，其余文件各自独立成关，避免按扫描顺序猜测归属。这里仅处理文件命名，未解析元数据中显式指定的分面路径。
- `berries.game.levels.parse_mod_name(stem)` 接收不含目录和扩展名的文件名，提供原始编号文本、数值编号、名称和候选面别。关卡组装、扫描排序和 HeartSide 后置共用此解析。已组装的地图始终按 `Level.sid` 和实际面别查询进度。
- 仅有文件路径时，实体审计按地图集、数值编号和精确名称匹配存档中实际存在的 A 面 SID。独立预览的初见查询回调无法枚举 SID，只检查文件自身作为独立关卡，以及保留原编号拼写的常见 A 面命名。多个候选同时命中时不推断归属。调用方已知 `LevelRef` 时应显式传入，以免历史存档或编号拼写差异影响查询。

### SID 到 LevelSet 的归属规则

- Campaign 在此对应 Everest 的 LevelSet。对非空 SID，归属取最后一个 `/` 之前的原始文本。例如 `Cdog/ExtendedCSides/Example` 属于 `Cdog/ExtendedCSides`。不能只取首段或用模块名推断归属。
- `berries.game.saves.progress.level.campaign_name(sid)` 统一提供上述派生，空 SID 抛出 `ValueError`；存档的加载校验、成员归属、冲突修复及转移范围复用该函数，不各自实现路径拆分。
- 没有 `/` 的非空 SID 属于空字符串 LevelSet；原版已映射 SID 如 `Celeste/1-ForsakenCity` 属于 `Celeste`。不能统一把无分隔符的 SID 当作原版。
- 不折叠大小写、替换分隔符、折叠点段或删去扩展名；这里处理的是最终 SID，不是要先规范化的地图文件路径。尤其不能用宿主 `Path.parent` 改写其语义。
- Everest 在 SID 为 null 或空字符串时回退 `Celeste`，这是 getter 的回退行为，不表示存档新增接口可以缺少有效身份；无 SID 的原版数字 ID 先按内置 tuple 解析，未知 ID 不生成身份。解析前拒绝负数，不能让 Python 的负索引规则将其解释成原版地图。
- 存档 API 的扁平新增和 `move_level_progress()` 由 SID 推导归属；Campaign 成员和分区索引的新增／替换统一检查归属，所有写入同步索引。严格加载拒绝错放，宽松加载允许观察输入中的错放记录，写出要求修复；加载时完成分区内重复消歧，活动区与回收区可保留同 SID 的不同历史，查询直接使用已建索引。缺失父结构不隐式创建。具体游戏丢进度路径和约束背景见 [存档容器](saves-containers.md)。
- 证据：[Everest AreaData.LevelSet](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/AreaData.cs#L79)，本地参考 `.pist/references/Everest/Celeste.Mod.mm/Patches/AreaData.cs` 约 79–94 行。

### Ender's Blender 统计键

- 按 SID 与 side 查询时保持 SID 原文；A side 使用 SID，B/C side 分别追加 `_B`、`_C`。这是 Mod 的序列化编码，不是地图文件名的 `-B`、`-C` 组装规则。
- 该编码没有转义或额外的 side 字段，因此 `Example_B` 既可能是该 SID 的 A side，也可能是 SID `Example` 的 B side。全量枚举保留原始 protocol key；不得自动剥离后缀并声称已得到唯一的最终身份。
- 证据：Enders-Blender `Source/EndHelperModule.cs` 的 `mapNameSide_Internal` 构造（约 461–463 行）。

### 房间原名与运行时房间名

- BinaryPacker 房间原名按精确字符串保存和索引。Everest 的 Mod 地图预处理以 `:` 分隔原名和旧式房间标签，并处理可选的 `lvl_` 前缀。Celeste 构造 `LevelData` 时移除该前缀。原版地图跳过 Everest 的房间标签预处理。见 [Everest 的地图预处理入口](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Patches/MapData.cs#L166-L180) 和 [房间名处理](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Core/CoreMapDataProcessor.cs#L136-L143)。
- Celeste 在 `Level.cs` 中以 `levelData.Name` 和实体编号构造 `EntityID`。存档核对、重复实例检测和全收集判定都使用 `berries.game.maps.runtime_room_name()` 从地图原名派生运行时房间名，只处理地图一侧，存档中的房间名原样比较。例如 Mod 房间 `lvl_10zb:cp` 的 1 号实体对应存档 `10zb:1`。多个实体命中相同运行时 ID 时，不能据此确认相关收集品已全收集。预览、路线排除键和审计来源仍使用地图原名。
- Pist 用 `MapRoom.runtime_name` 匹配 Ender's Blender 的房间统计键。匹配前将两边的 CRLF 转成 LF，因为本机 Blender 使用的 YamlDotNet 会在块字符串回读时做此转换。匹配区分其余字符，包括 Blender 的分段后缀。只有能唯一匹配到房间的统计才会显示，无法匹配的房间仍占原编号的位置。

### Mod metadata 与 dependency 名称

- metadata 名称与 dependency 名称是 Everest 加载器的身份字符串，不是 Dialog key。
- 依赖查找以普通字符串相等比较，`TryGetDependency` 将精确的 `EverestCore` 映射到 `Everest`。在此之前，`EverestModuleMetadata.PostParse` 按声明顺序查找首个必需核心依赖，遇到旧名 `API` 时改作 `Everest`，找到核心后停止。Berries 保留清单原文，加载时解释别名。
- 证据：`Everest.Loader.cs` 的 `TryGetDependency`（约 961–973 行）。

### Mod 文件名、清单与启停名单

Everest `790e3a5` 的 `Everest.Loader.cs` 约 109–141、179–193 行以 Mod 文件名精确查表，名单逐行先判断行首 `#`，再去除首尾空白。只发现以小写 `.zip` 结尾的文件，目录排除精确的 `Cache`。Berries 保留扫描得到的拼写；导出时拒绝会被解释为注释、被裁剪或拆成多行的文件名。预演添加 Mod 时，实际落盘能否共存按宿主 `Path` 语义检查。

启停、移除、影响查询以及 `resolve()` 的 `keep_enabled` 和 `keep_disabled` 直接接受精确的文件名字符串。求解目标和冲突规则只接受模块名或 `ModuleSpec`。`DepGraph.iter_dependencies()` 接受模块名或图中的 `ModInfo`，`iter_dependents()` 按模块名反查。CLI 的依赖查询用 `--file` 查找 Mod，反查时展开 Mod 内全部模块名。CLI 的 `resolve` 将 `--name`、`--file` 和 `--exclude` 分别传给 `targets`、`keep_enabled` 和 `keep_disabled`。

同文件约 274–298、364–388 行的 `LoadZip` 按归档顺序使用首个原始名称为 `everest.yaml` 或 `everest.yml` 的条目，`LoadDir` 按宿主路径优先查找 `everest.yaml`。Berries 在两类来源上分别遵循该选择。ZIP 与目录各自的发现排序沿用 Python 字符串顺序，未模拟 .NET 随区域设置变化的排序。

同文件约 341–349、423–431 行在没有反序列化结果时使用 dummy 身份。ZIP 名称取 `_zip_` 加去掉最后一个扩展名的文件名，目录名称取 `_dir_` 加完整目录名，均保留原始大小写。ZIP 中只有 `EVEREST.YAML` 时按缺少清单处理，Mod 仍参与加载。启停名单继续使用实际文件名或目录名。

### Dialog key

- `Dialog.Get` 与 `Dialog.Has` 会先运行 `DialogKeyify`：将 `/`、`-`、`+`、空格替换为 `_`，然后查询。
- 游戏的 `Language.Dialog` 使用 `StringComparer.OrdinalIgnoreCase`；Pist 的 `CaseFoldDict` 使用 Python `str.casefold()`。两者均忽略大小写，但 Unicode 比较规则不完全相同，不能声称身份语义完全一致。
- 路径到 `dialog_key` 的结构转换仍先遵循虚拟地图路径规则；Dialog 查询不敏感不能反推 SID 或资源路径不敏感。
- 地图标题使用组装后的 `Level.dialog_key`。Mod 章节按主地图路径派生；文件若被归入别的章节作为 B/C 面，则共用所属章节的名称。文件若独立成章，文件名中的 `-B` 或 `-C` 仍参与键转换。原版章节使用 `AREA_*` 键。
- 证据：`Everest/Extensions.cs` 的 `DialogKeyify`（约 130 行），`Everest/Patches/Dialog.cs` 的 `Get` / `Has`（约 176–213 行），以及 Celeste `Language.cs` 的 `Language.Dialog` 初始化（约 45 行）。

#### Python casefold 与 .NET OrdinalIgnoreCase 的边界

Python `casefold()` 使用 Unicode 完整大小写折叠，允许一个字符展开为多个字符，例如 `ß` 折叠为 `ss`；.NET `OrdinalIgnoreCase` 不采用这种多字符展开。因此 `Straße` 与 `STRASSE` 在 Pist 的 `CaseFoldDict` 中视为同键，在游戏的比较器中不是同键。当前实现保留这一已知差异：极少数 Unicode Dialog key 可能在 Pist 中发生游戏里不存在的覆盖或误命中，本次仅澄清文档，不替换比较器。

普通 ASCII 字母大小写比较一致，不能据此泛化到所有 Unicode 字符，不同运行时的 Unicode 数据版本也可能不同。大小写折叠也不是 NFC 等通用 Unicode 归一化。这一限制仅涉及使用 `CaseFoldDict` 的查询，不能扩展为 ZIP 路径、SID、Mod 文件名或模块名忽略大小写的依据。

参考：[Python str.casefold](https://docs.python.org/3/library/stdtypes.html#str.casefold)、[.NET StringComparer.OrdinalIgnoreCase](https://learn.microsoft.com/en-us/dotnet/api/system.stringcomparer.ordinalignorecase?view=net-8.0)。

### Dialog 语言文件

- Everest 仅把精确位于 `Dialog/` 且扩展名为小写 `.txt` 的资源识别为普通 Dialog 文件。
- Mod 资源发现按 ZIP 中央目录中的虚拟路径首次注册顺序枚举直接语言文件，具体字节按上文的 ZIP 成员规则选取。同一语言的多个拼写按注册顺序覆盖。通用 `ZipPath.iterdir()` 仍按名称排序，`dialog.load_dir()` 保留传入目录自己的枚举顺序。
- 资源被识别后，加载器使用 `OrdinalIgnoreCase` 匹配完整的无扩展名虚拟路径；因此 `English.txt`、`english.txt` 与 `ENGLISH.txt` 表示同一语言文件。
- Pist 保持目录和扩展名的精确语义，只在已支持语言的文件名匹配处忽略大小写；这不是通用虚拟资源路径规则。
- 证据：Everest `Everest.Content.cs` 的 `GuessType` / `MatchExtension`（约 736、855 行），`Patches/Language.cs` 的 `_GetLanguageText`（约 252 行），以及 `Patches/Dialog.cs` 的 `_GetFiles`（约 46 行）。

### 扩展名

- `Path.suffix` 仅适合本地路径的结构读取，`PurePosixPath.suffix` 仅适合虚拟路径的结构读取。
- 两者都不定义扩展名的大小写比较规则；模拟 Everest 资源扫描时，遵循其精确的 `.bin` 检查。
- Pist 若为用户输入刻意采用更宽松的发现规则，必须记录范围并测试。

## 产品规则与外部事实分开记录

外部实现的事实和 Pist 的产品策略不能混为一谈。例如 CollabUtils2 可把某些嵌套路径解释为大厅相关 LevelSet，而浏览器为了稳定的静态地图集展示，可能只把特定目录层级展示为大厅。前者应引用源码；后者应注明为 Pist 策略，并单独测试。产品策略不能悄悄改变 SID 或资源路径的身份比较规则。

## 维护与测试要求

- 新出现的比较类别必须在本页补充：对象、选用的表示、身份语义，以及可复查的实现/平台证据（仓库、文件和大致位置即可）。
- 如果故意偏离外部实现，记录偏离原因、仅影响的边界和回退行为；不要以全局“兼容”分支扩大偏离范围。
- 对可能分歧的身份规则补测试：大小写不同、`\\` 与 `/`、点段、扩展名大小写，或同名不同来源；测试只覆盖当前类别实际有语义的维度。
- 代码 review 时，任何新增的 `casefold()`、`lower()`、`Path(...)`、`PurePosixPath(...)`、扩展名比较或字符串拼接键，都应回链到本页的类别或在同一变更新增证据。
