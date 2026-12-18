# Berries 更新日志

本文件记录 Berries 公共包的重要变更；Pist 应用的发布记录见 [Pist 更新日志](../pist/CHANGELOG.md)。0.3.0 起独立记录发布说明；更早的变更保留在仓库历史和 Pist 更新日志中。

## 0.6.0 — 2026-12-18（内部版本）

### Mod 管理

- 新增 `berries mods` 命令和 `berries.game.mods.ModManager`。可查询已安装包、依赖和反向依赖，诊断加载问题，按模块名或文件名递归启用、禁用 Mod。启停默认只预览，加 `--apply` 才写回黑名单。
- `resolve` 根据目标和冲突规则求解可加载的组合，支持导出黑白名单。`add` 和 `remove` 预览依赖缺口、受影响的包及可移除的依赖，不改动 Mod 文件。详见[管理本地 Mod](../docs/berries-usage.md#管理本地-mod)。
- `inspect()` 提供模块状态、版本候选和依赖缺口。求解失败时，`ResolutionConflict` 汇总目标、依赖、重名、冲突规则和必需依赖环，`ResolutionLimit` 表示达到求解上限。

### 不兼容调整

- `MapProgress.reset()` 现在将该面的草莓累计与历史差额一起清零，仍不联动父级累计。清空和移动操作同样清零源面的草莓累计，并按实际移除的实例数扣减地图集草莓和全档金莓累计。移除 `reset_copy()`，需要独立的空进度时直接构造 `MapProgress()`。
- Collab 保留会话由 `SessionInput` 改为 `LazySession`，通过 `.value` 读取、替换或删除当前值。外层键与 XML SID 不一致时可读取并修复会话，主动赋值和写出仍校验归属。移除 `get_session(observe_decode=...)`，调用方可用只读属性 `.has_value` 判断本次读取是否需要解析 XML。
- 移除存档读取参数 `unknown` 和 `UnknownFieldPolicy`。未知字段默认触发异常，允许忽略时在实际解析操作外使用 `unknown_fields_context(warn=True)`。惰性会话首次解析时使用当时的设置。
- `Localizer` 和地图预览的 `dialogs` 参数使用 `berries.game.localizer.LocalizedDialogs`，要求每种语言的 Dialog key 支持忽略大小写查询。普通嵌套字典可先传给 `dialog.Catalog.from_raw()`。
- `StrPath`、`TextFile`、`BinaryFile` 和 `AnyFile` 统一从 `berries.types` 导入。`NonEmptyStr`、`DecimalInt` 和 `parse_decimal_int` 移至 `berries.pydantic_types`。文件读写函数仍从 `berries.file_io` 导入。
- `ModScanner`、`ScannedMod`、`ModScanReport`、`ModScanProgress`、`ModScanStage` 和 `ModScanError` 统一从 `berries.game.mod_scan` 导入。`LocalMod` 仍可从 `berries` 或 `berries.game.mods` 导入。
- `ModMap` 只接受 `LocalMod`，从扫描结果构造地图使用 `ModMap(path, snapshot.mod)`。物理包统一通过 `map_file.mod` 访问，移除 `ModMap.package` 和泛型参数。`Campaign.uses_mod()` 接收 `LocalMod`，通过 `CampaignCatalog.mod_for(map_file)` 查询当前目录的 `ScannedMod` 快照。扫描报告 JSON 保留顶层的 `path` 和 `filename`。内容根不存在时，`content.open_root()` 会传播 `FileNotFoundError`。
- `GameInstallation` 和 `VanillaContent` 改为普通类，独立实例各自持有缓存。比较资源路径时使用 `.path`。移除扫描器内部中间类型 `DisabledMod`，扫描报告仍提供禁用包文件名和元数据名称。
- Dialog 文档中的行、定义、命令、头像、引用和注释节点以及存档中的 `PersonalBests` 使用 `slots`。已有字段仍可编辑，不支持直接附加任意新属性。
- 移除 `dialog.FrozenCatalog`，扫描快照直接使用 `frozendict[str, dialog.FrozenDialog]`。语言集合参数和属性由 `langs`、`dialog_langs` 改为 `languages`、`dialog_languages`。
- `ContentPath` 和路径校验函数统一从 `berries.game.content` 导入。地图、地图集与 SID 的查询键转换迁至 `berries.game.dialog_keys`。`dialog.load_dir()` 移除 `strict` 参数，游戏目录名由 `content.iter_dialog_files()` 检查。
- 地图与 Dialog 文件发现统一由 `berries.game.content` 提供，使用 `content.iter_map_files()` 和 `content.iter_dialog_files()`。
- `dialog.load_dir()` 移除 `source=` 参数。`DialogReadError.path` 取代 `root` 和 `file_path`，保留原始异常 `cause`。移除 `filesystem` 和 `game.content` 中的 `source_path()`、`relative_directory()`。
- `MapPreview` 的初始标题由调用方通过必填的 `title` 参数提供。
- `Localization` 改名为 `Localizer`，可从 `berries` 或 `berries.game.localizer` 导入。
- 章节名统一通过 `Localizer.level_name()` 或 `level_names()` 查询。移除 `Map.dialog_key` 和按地图文件查标题的方法。单名称查询缺少翻译时返回 `None`，需要默认名称时显式调用对应的 `*_fallback()`。
- `Map.open()` 返回二进制流。移除 `maps.map_entry()` 和 `ContentEntry` 层级。`Map.open_root()`、`LocalMod.open_root()` 和 `content.open_root(path)` 借出 `FileSystemPath`，即原生 `Path` 或只读的 `ZipPath`。目录保留宿主写入能力，外部虚拟路径先用 `ContentPath` 校验再拼接。
- 使用 `content.open_zip_root(archive)` 借用已打开的 `ContentZipFile`。路径查询和遍历由 `ZipPath` 提供，`ZipMemberIndex` 仅保留 `entries` 与 `invalid_paths`。Mod 地图枚举失败会报告具体目录，错误回调返回后继续读取可访问的子树。
- `Campaign` 构造时校验目录必须是 `Maps` 或其子目录。`resolve_campaign_refs()` 的匹配结果和缺失引用、`assemble_mod_levels()`、`assemble_vanilla_levels()` 及 `vanilla.load_maps()` 返回的集合改用列表。
- BinaryPacker 读取时用 `on_conflict(old, new)` 处理每次房名冲突，参数名由 `on_conflicts` 改为单数。
- `ZipFileSystem` 使用 `keep_last=True` 选择最后一个同名成员，传入 `False` 选择第一个。
- `dialog.Catalog` 改为按语言加载和求值的只读映射。`dialog.load_dir()` 和 `dialog.merge()` 仍返回可编辑的字典。`CampaignCatalog.dialogs` 根据原始快照延迟求值。

### 新增

- `berries.pydantic_types.JsonObject` 表示以字符串为键的 JSON 对象。`berries.game.dialog.DialogDefinitions` 按语言代码索引原始定义，每种语言的 `DialogEntries` 按 Dialog key 索引文本。`berries.game.levels.LevelRef` 表示由 `Level` 和 `LevelSide` 组成的二元组，按 SID 索引时仍使用 `MapKey`。
- `LocalMod` 和 `ModScanner` 对空白或多行 Collab ID 发出警告。空白 ID 视为缺失，多行 ID 保留各行并统一为 LF。扫描时可用 `on_collab_id_notice` 收集提示。
- 可用 `LocalMod(path)` 和 `GameInstallation.vanilla` 独立枚举地图并按需读取 Dialog。`dialog.Catalog.merge()` 按来源顺序合并原始定义，`preload()` 支持批量加载。`dialog.load_files()` 支持只提供名称与字节读取的文件。
- 同一 ZIP 中仅大小写不同的同语言文件按资源注册顺序覆盖。
- 新增 `berries.filesystem.CompositePath`，可在归档关闭后计算跨容器的相对路径。`ZipPath.as_composite()` 和 `ZipPath.relative_to(宿主目录)` 返回组合路径，同一 ZIP 视图内的相对路径仍为 `PurePosixPath`。
- `Localizer.collab_name()` 按 Collab ID 查询单个本地化标题，使用该合集大厅地图集的候选键。
- `berries.filesystem.ReadablePath` 描述只读目录与文件的最小操作。`filesystem.location()` 提取独立于读取会话的路径。匿名 ZIP 保留归档内路径，自定义读取器使用自身名称。
- `dialog.load_dir(languages=...)`、`ModScanner(dialog_languages=...)` 和 `CampaignCatalog.from_game_dir(dialog_languages=...)` 支持按语言筛选 Dialog。
- `Document.header` 保留开头的游离正文及此前的注释和空行。其后紧邻第一条赋值的注释和空行仍随条目移动。

### 修复

- 按 Everest 的文件名规则合并 Mod 地图的不同面，保留 A 面的 SID。核对存档收集实体时使用运行时房间名，地图编辑和定位仍使用原始房间名。
- Mod 扫描区分清单格式错误与包读取失败，按 Everest 的规则为缺失或无效的清单生成占位元数据。读取损坏 ZIP 时保留包路径及原始异常。
- 黑白名单写入后能正确回读以 U+FEFF 开头的文件名。新增预览会检查 `Mods` 目录中的所有已占用名称，包括扫描时跳过的包。
- Campaign 名称先在所选语言和英语中查带 `levelset_` 前缀的键，再尝试裸键。空 LevelSet 只查 `levelset_`。显式空翻译也算命中。缺少翻译时，Campaign 的回退名称遵循 Everest 的 `SpacedPascalCase` 规则，空 LevelSet 的回退为 `{levelset_}`。

## 0.5.0 — 2026-12-09（内部版本）

### 不兼容调整

- `TextDocIOMixin.read()` 和 `write()` 接收路径、文本流或二进制流。默认按 UTF-8 解码字节并保留原换行。写路径或二进制流默认使用 UTF-8，也可指定 `encoding`。写二进制流返回字节数，写路径或文本流返回字符数。仅需序列化结果时使用 `tostring()`，需要字节时自行编码。
- `MainSave` 和 `ModBackupSave` 的 XML 字节入口改为 `frombytes(data, encoding=None)`。使用 `tobytes(encoding)` 可生成带匹配编码声明的 XML 字节。
- XML 存档的 `read()` 接收路径、文本流或二进制流。文本流使用已解码的内容，路径和二进制流从字节内容识别编码。
- XML 存档的 `write()` 支持二进制流，并为显式指定编码的输出及带编码的文本流生成匹配的 XML 声明。
- YAML 存档用 `fromstring()` 读取文本，用 `frombytes()` 读取字节。`read()` 和 `write()` 支持二进制流，路径和二进制流可显式指定 `encoding`。默认读取识别 BOM，默认写出使用 UTF-8。
- 移除通用存档基类 `Save`。自定义 Mod 存档继承 `ModSave` 来声明文件名所需的模块名，并按需使用 `XmlFile`、`YamlFile` 或自行实现读取。通用文本读写由 `berries.text_doc_io.TextDocIOMixin` 提供。
- 移除 `berries.containers`，派生键、身份和大小写折叠容器直接从 `collex` 导入，依赖版本要求为 `>=0.3.0,<0.4`。比较 Dialog 项与普通字典时，可以用 `.casefolded` 显式取得规范化映射。
- BinaryPacker 的房间编排按原始房名索引。使用 `rooms.insert_before(anchor, room)` 插入，使用 `rooms[name] = room` 追加或替换，使用 `rooms.rename(old, new)` 在原位置改名。可编辑房间须有字符串类型的 `name`。

- 移除 Map、Level 和 Campaign 的 `merge_*_progress()` 与 `overwrite_*_progress()` 快捷入口。改用对应的 `copy_*_progress(..., mode='merge')` 或 `copy_*_progress(..., mode='overwrite')`，可同时传入两端 Blender 存档。
- `CampaignProgress.tostring()`、`LevelProgress.tostring()` 和 `MapProgress.tostring()` 统一返回 `str`。需要 UTF-8 字节时调用 `tostring().encode('utf-8')`，需要 XML 节点时调用 `to_xml()`。
- Dialog 整理为 `berries.game.dialog` 包。`compose()` 和 `serialize()` 取代 `DialogFile`，`loads()` 和 `load_dir()` 取代旧的数据读取入口。节点可以直接编辑，语义改名会同步修改定义与引用。
- Dialog 读取使用 `mode` 选择原始、规范化、引用展开或清理结果。默认清理用 LF 表示换行、FF 表示换页，两个分隔符可单独指定。定向改名使用 `rename()` 和 `rename_many()`，原地更新定义和引用节点，包括控制命令里的引用。不可变快照由调用方构造。
- Dialog 按 Everest 的字符类别识别定义，并直接从右向左匹配控制命令。读取模式参数无效时抛出 `ValueError`。
- `Catalog` 表示可变的多语言映射，冻结快照使用 `FrozenCatalog`。
- Dialog 的方括号头像语法使用独立的 `PortraitDisplay` 节点。定义映射支持 `dump()` 和 `dumps()` 写出，也可直接用 `rename()` 或 `rename_many()` 原地替换定义与引用。

### 新增

- Dialog CST 保留注释、空白、命令拼法和重复定义。`load()`、`loads()` 和 `load_dir()` 支持读取原始定义。原版与启用 Mod 的定义合并后再展开引用，使引用可以读取最终覆盖值。
- `MapData.transform()` 和 `MapElement.transform()` 支持编辑、删除及新增深层节点，由库重建受影响的父链。
- 补充 [Everest 地图元数据说明](../docs/map-metadata.md)，记录外部 YAML、BIN 的字段位置、各面覆写条件和缺失值语义。

### 修复

- 地图名称解析和地图预览保留 Dialog 中显式留空的地图名，仅在缺少翻译时回退到路径名称。预览也保留调用方显式传入的空标题。
- Dialog 展示文本支持一条正文中的多个独立引用，缺失引用与闭合循环的引用显示为 `[XXX]`。

## 0.4.0 — 2026-11-19

### 存档与通用能力

- 主存档通过 `CombinedLevelIndex` 提供原版和活动 Mod 的实时 SID 视图，按原版、Mod 的顺序遍历；`save.mods.flat_levels` 仅覆盖活动 Mod，回收区继续独立查询。修改成员集合时同步维护关联索引。
- 存档的 Campaign 和 Level 成员集合支持从首端或末端弹出，普通批量更新逐项校验并应用，后续项失败时保留此前成功的修改。
- 新增支持顺序操作的 `KeyedOrderedDict` 和按对象身份匹配键的 `IdentityDict`。详见[派生键容器](../docs/keyed-dict.md)。
- 地图解码、Collab 惰性会话解析和 GameBanana 查询提供可选观察接口，供调用方采集操作阶段、输入大小、缓存命中和请求事件。

### 修复

- 允许读写 Everest 为未加载、名称为空的地图集保存的 `UnlockedAreas=-1`；有名称的地图集仍要求非负值。
- 修复 GameBanana 客户端异步上下文管理器的弃用类型注解。

### 不兼容调整

- 空槽查找由 `SavesDir.find_empty_slot()` 迁至 `saves.slots.find_empty()`。`install_mod_progress()` 接收完整 `ModSaveData`，可直接传入主存档或备份对象，使用 `.mods` 视图的调用需要改用其来源对象。
- 替换原版或 Campaign 的关卡集合时，向 `vanilla.levels` 或 `campaign.levels` 赋予同名的 `LevelMembers`。访问进度及冲突候选的身份时，Campaign 使用 `.name`，Level 使用 `.sid`。详见[存档 API](../docs/saves-domain-api.md)和[存档容器](../docs/saves-containers.md)。
- `KeyedDict.update()` 每次接收一个输入；原先一次传入多个输入的调用需依次更新。

## 0.3.0 — 2026-10-27

### 存档读取与编辑

- 提供主存档、Everest Mod 进度备份、CollabUtils2、Ender's Blender 与 CommunalHelper 存档的领域模型及显式读写能力；一次性读取、内存编辑、显式写出，不持有文件会话，不自动保存或备份。
- 提供 `SavesDir`、`SaveSlots` 与 `SaveSlot`，协调槽位定位、空槽查找及伴随文件；槽位序列缓存范围并支持显式失效。
- 按 Campaign、Level、Map 组织进度，提供活动区与回收区的实时索引、冲突回调和受约束的成员修改；原版进度通过专用视图访问。
- 支持地图、Level 与 Campaign 进度的复制、移动、合并、覆盖和清空，联动死亡数、时长、草莓与金草莓计数、诗句、Summit Gems 和显式指定的 Custom Summit Gem 键。
- 支持主存档活动会话与 Collab 保留会话转移、目标会话冲突处理，以及独立 Mod session 文件的复制、移动与清理。跨文件操作不提供事务或自动回滚。
- 主会话使用完整领域对象，Collab 保留会话按需解析；Ender's Blender 房间统计使用普通字典。
- 严格读取限定游戏正常输出的数据；宽松读取允许游戏可读取的异常结构以便修复，写出拒绝已知会导致错误行为的不一致。未知字段采用报错或警告策略，不承诺保留未知内容。
- XML 改用 lxml，并统一声明式字段编解码；严格模式校验游戏计时的 17 ms 步长，RTA 计时除外。`LastSave` 以只读文本保留。

### 精确时长

- `berries.game.duration.Duration` 使用有理数秒无损表示正负时长，提供 .NET ticks、游戏计时帧、`timedelta` 的显式转换及精度对齐。
- 支持分量构造与查询、算术与比较、`strftime()`／`strptime()` 和 `__format__()`；格式支持累计小时及可选分支，内置游戏计时器显示格式。

### 地图、Mod 与通用能力

- 明确平台读取与应用策略的边界：扫描错误通过回调交给调用方，展示策略和缓存指纹不再属于公共游戏模型。
- 合并地图模型并以 `VanillaMap`／`ModMap` 表达来源；Mod 地图直接持有所属 Mod。地图集由 `CampaignCatalog` 协调加载。
- 将任意 Dialog key 的语言选择收敛至本地化模块；地图、Level 与 Campaign 通过属性提供 Dialog key。
- 修复 ZIP 原始条目定位、同名条目覆盖及文件与目录共存；忽略隐藏目录，对含相对路径段和连续斜杠的条目提供分级提示，并明确与 Everest 的兼容边界。
- 提供 `KeyedDict` 等可复用容器，补充公共接口示例与设计说明。

### 不兼容调整

- 存档读取、编辑与进度查询接口已重构，旧 Reader、文件会话及部分包装接口不再保留；迁移请参考 [存档 API](../docs/saves-domain-api.md) 和 [存档容器](../docs/saves-containers.md)。
- 地图与地图集类型、Mod 来源访问、本地化接口及部分公开名称已调整；不再提供扫描报告的 JSON 还原接口。
- `Duration` 的单位转换、格式化与精度语义已调整；不与 `timedelta` 隐式混合运算，使用显式转换。详见 [时长设计](../docs/finished/duration-design.md)。
- `LevelSide` 使用整数枚举表示 side 位置；存档中 Area／Mode／LevelSet 对应的领域名称统一为 Level／side／Campaign。

依赖图等仍处于接口草案阶段的能力不作为本次可用功能发布。
