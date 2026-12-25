# Berries 更新日志

本文件记录 Berries 公共包的重要变更；Pist 应用的发布记录见 [Pist 更新日志](../pist/CHANGELOG.md)。0.3.0 起独立记录发布说明；更早的变更保留在仓库历史和 Pist 更新日志中。

## 0.7.0 — 2026-12-26（内部版本）

### 命令行

- 新增 `info` 和 `config`。游戏目录由位置参数改为 `-g` / `--game-dir`，可按用户或项目保存游戏目录、语言、输出格式和求解设置。Python 入口改为 `berries.cli.main`。
- `maps` 支持搜索已加载的地图、追踪同路径覆盖，以及按 SID、BIN、目录或 ZIP 查询房间、地形、实体、触发器和元数据。`dialog definitions` 按加载顺序列出指定键的来源、行号、原文和最终文本。
- `mods` 新增模块详情、重名候选、依赖根节点、孤立依赖和加载顺序查询。可分别查看 Mod 资源加载顺序和模块注册顺序。`gaps` 可只看已注册模块或完全缺失的依赖。
- Mod 启停和移除预览改用精确文件名或目录名。依赖查询和求解改用 `-n` 指定模块、`-f` 指定文件，移除 `name:` 和 `file:` 前缀语法。`resolve` 支持增量求解，递归启用、添加预览和求解均可排除文件、指定模块冲突和要求兼容的可选依赖。

### 安装检测与 Mod 管理

- 从游戏程序集检测 Celeste 和 Everest 版本，依赖检查默认使用检测结果，可用 `BuiltinVersions` 分别覆盖。支持按 `EverestXDGFlag` 定位加载器数据目录。确认是原版安装时，地图目录会忽略残留的 Mod。
- `GameInstallation.path` 改为 `game_dir`，通过 `mod_loader` 获取加载器版本、目录和 `scan_mods()`。原先的 `game.load_catalog()` 改用 `CampaignCatalog.from_installation(game)`，也可直接使用 `CampaignCatalog.from_game_dir()`。
- 新增[自定义加载策略](../docs/berries-usage.md#加载顺序和自定义策略)。依赖检查、求解验证、地图目录和 Dialog 溯源可以共用同一策略，默认按官方 Everest 规则静态推演。`ModScanner.scan(selection=...)` 可按内存中的名单读取资源，无需写回黑名单。
- 依赖声明查询移至 `manager.graph.iter_dependencies()` 和 `iter_dependents()`，返回的 `DepDeclaration` 改名为 `DepDecl`。同一模块内等价的重复声明只返回第一条。`ModView.iter_root_causes()` 和 `iter_dep_chains()` 可追溯阻塞原因和依赖路径。
- `resolve()` 按模块名或 `ModuleSpec` 求解，按文件名指定 `keep_enabled` 和 `keep_disabled`。`ModConflict` 改为 `ModConflictRule`，按模块名或版本要求匹配。`add()` 可直接接收 `ModInfo`，`with_added()` 可只扩充候选。新增预览保留原有 Mod 的相对顺序。
- 各项计划可直接读取 `selection`、`loading` 和 `issues`，通过 `inspect()` 查询变更后的状态。`resolve()` 返回 `ModResolvePlan`，添加预览的启用计划字段从 `addition.plan` 移至 `addition` 本身。

### Python 接口迁移

- `berries.game.mods` 直接导出 `LocalMod`、`ModReader`、`ModScanner` 和 `ModManager`。扫描接口从 `game.mod_scan` 移至 `game.mods.scanner`。`InstalledMod`、`ScannedMod` 改为 `ModInfo`、`ModSnapshot`，用 `primary` 和 `module_names` 查询首条声明和全部模块名。其他导入见[接口索引](../docs/berries-usage.md#选择-mod-接口)。
- `ModScanner` 的单项读取方法改为 `read_mod_info()` 和 `read_mod_snapshot()`。参数 `temporary_blacklist_path`、`on_collab_id_notice` 改为 `temp_blacklist_path`、`on_collab_id_warning`。`ModScanError` 用 `mod_path` 和 `relpath` 分别表示 Mod 路径和内部相对路径。
- 用 `with mod.open() as reader` 代替 `LocalMod.open_root()`，可在同一次打开中读取清单、Collab ID、地图和 Dialog。`LocalMod` 和 `VanillaContent` 的 `dialogs` 属性改为 `dialog_catalog()` 方法。
- `update_list()` 取代 `apply_blacklist_changes()`，可更新黑名单和白名单。读取名单时过滤注释与空行。
- 原 `game.everest` 中的清单模型移至 `game.mods.manifest`，`ModMetadata` 和原依赖声明 `Dependency` 分别改为 `ModuleMeta` 和 `ModuleSpec`。`Version` 移至 `game.version`，用构造器代替 `parse()`，用 `as_tuple()` 读取分量。判等、哈希和字符串转换按数值分量处理，原文从 `text` 读取。
- 新增 `trace_dialog()` 和 `dialog.iter_definitions()`。写出和重命名定义时校验键名。`Localizer` 的关卡、地图集和 Collab 名称查询均支持 `fallback=True`，显式空译文保持为空，缺失的关卡标题按游戏规则显示占位符。
- `FileSystemPath` 改为 `FSPath`。`ZipFileSystem` 新增 `normalize_seps` 和 `reject_drive_prefix`，可查询选中的成员及无效路径。`content.open_zip_root()` 可借用标准库 `ZipFile`，移除 `ContentZipFile`。
- `GameBananaFile.mods` 改为 `modules`，条目类型改为 `GameBananaModule`。按模块名检查收录情况使用 `GameBananaSubmission.contains_module()`。

### 存档

- 移动 Mod 会话时，同一文件系统内直接替换目标文件，仅跨文件系统时复制后移除源文件。

## 0.6.0 — 2026-12-18（内部版本）

### Mod 管理

- 新增 `berries mods` 命令和 `berries.game.mods.ModManager`。可查询已安装包、依赖和反向依赖，诊断加载问题，按模块名或文件名递归启用、禁用 Mod。启停默认只预览，加 `--apply` 才写回黑名单。
- `resolve` 根据目标和冲突规则求解可加载的组合，支持导出黑白名单。`add` 和 `remove` 预览依赖缺口、受影响的包及可移除的依赖，不改动 Mod 文件。详见[管理本地 Mod](../docs/berries-usage.md#管理本地-mod)。
- `ModScanner.scan_manifests()` 仅读取各包的清单，包括禁用包。`ModManager.inspect()` 提供模块状态、版本候选和依赖缺口。求解失败时，`ResolutionConflict` 汇总无法同时满足的条件，`ResolutionLimit` 表示达到求解上限。

### 存档

- `MapProgress.reset()` 现在会清零该面的草莓累计，包括原先保留的历史差额。直接调用仍不改变父级累计。清空或移动进度时，源面的累计同样清零，地图集草莓和全档金莓累计按实际移除的实例数扣减。
- Collab 保留会话从 `SessionInput.session` 改用 `LazySession.value`。可以直接赋值替换会话，用 `del entry.value` 丢弃缓存。外层键与 XML SID 不一致时可先读取再修复，主动赋值和写出时校验归属。原先通过 `get_session(observe_decode=...)` 观察解析的调用方，可用 `.has_value` 判断读取是否会触发解析。
- 移除读取参数 `unknown` 和 `UnknownFieldPolicy`。未知字段默认触发异常。原先传入 `unknown='warn'` 的调用方，改为在实际解析时使用 `unknown_fields_context(warn=True)`。惰性会话在首次解析时读取该设置。

### Mod 扫描与资源访问

- `ModScanner`、`ModScanReport`、`ModScanProgress`、`ModScanStage` 和 `ModScanError` 从 `berries.game.mods` 移至 `berries.game.mod_scan`。扫描结果从 `DirMod`、`ZipMod` 统一为 `ScannedMod`，用 `.is_archive` 区分来源。`InstalledMod` 保存包与清单信息，地图、Dialog 和 Collab ID 由 `ScannedMod` 提供。
- 新增 `LocalMod(path)` 和 `GameInstallation.vanilla`，可独立枚举地图和按需读取 Dialog。`GameInstallation` 实例不再按路径判等，需要比较安装路径时使用 `.path`。
- `ModMap` 和 `Campaign.uses_mod()` 改为接收 `LocalMod`。原先传入扫描结果的地方改用 `snapshot.mod`，例如 `ModMap(path, snapshot.mod)`。从地图反查扫描结果使用 `CampaignCatalog.mod_for(map_file)`。
- `Map.open()` 现在提供二进制流，原先的 `entry.read_bytes()` 改为 `stream.read()`。移除 `ContentEntry` 及其子类和 `maps.map_entry()`。遍历内容根目录使用 `Map.open_root()`、`LocalMod.open_root()` 或 `content.open_root(path)`，得到原生 `Path` 或只读的 `ZipPath`。
- 新增 `berries.filesystem`，提供目录与 ZIP 的统一读取接口。使用 `content.open_zip_root(archive)` 访问已打开的 `ContentZipFile`，原先由 `ZipMemberIndex` 提供的文件和目录查询改用 `ZipPath`。`filesystem.location()` 和 `CompositePath` 可在归档关闭后保留资源位置。
- 缺少清单的包现在会获得占位元数据。清单格式错误时默认警告并回退，包或清单读取失败时默认抛出 `ModScanError`。合法的空清单 `[]` 只保留物理包，不注册模块。
- 空白 Collab ID 按缺失处理，多行 ID 保留完整内容并统一换行。两种情况都会发出警告，可通过 `on_collab_id_notice` 收集。

### Dialog 与本地化

- `dialog.Catalog` 从可变字典别名改为按语言延迟求值的只读映射，`CampaignCatalog.dialogs` 使用该类型。可用 `Catalog.merge()` 合并多个来源，用 `preload()` 批量加载。需要可编辑字典时使用 `dialog.load_dir()` 或 `dialog.merge()`。
- 移除 `dialog.FrozenCatalog`，扫描快照中的 `dialogs` 改用 `frozendict[str, dialog.FrozenDialog]`。
- `dialog.load_dir()` 改为接收 `ReadablePath`，移除 `strict` 参数。游戏目录中的 Dialog 文件由 `content.iter_dialog_files()` 发现。`DialogReadError.path` 取代 `root` 和 `file_path`，保留原始异常 `cause`。
- 新增按语言筛选的参数 `dialog.load_dir(languages=...)`、`ModScanner(dialog_languages=...)` 和 `CampaignCatalog.from_game_dir(dialog_languages=...)`。`Document.header` 保留文件开头的游离正文及此前的注释和空行。
- `Localization` 改名为 `Localizer`，可从 `berries` 或 `berries.game.localizer` 导入，属性 `.langs` 改为 `.languages`。`Localizer` 和地图预览要求每种语言的 Dialog key 支持忽略大小写查询，普通嵌套字典可通过 `dialog.Catalog.from_raw()` 转换。
- 移除 `Map.dialog_key` 和按地图文件查询标题的 `map_name()`、`map_names()`。章节标题改用 `Localizer.level_name()` 或 `level_names()`，合集标题可用新增的 `collab_name()` 查询。`MapPreview` 的 `title` 参数改为必填。
- `level_name()` 和 `campaign_name()` 缺少翻译时返回 `None`，`campaign_name()` 不再接受 `default` 参数。需要默认名称时显式调用 `level_fallback()` 或 `campaign_fallback()`。
- 地图集名称先在所选语言和英语中查带 `levelset_` 前缀的键，再尝试裸键。显式空翻译也算命中。空 LevelSet 只查 `levelset_`，缺少翻译时的回退名称为 `{levelset_}`。
- `dialog.to_key()`、`key_from_map_file()` 和 `key_from_campaign_dir()` 分别迁至 `berries.game.dialog_keys` 的 `posix_key()`、`map_file_key()` 和 `campaign_dir_key()`。`dialog.language_from_filename()` 和 `dialog.LANGUAGE_FILENAMES` 分别改名为 `dialog.lang_from_filename()` 和 `dialog.LANG_FILENAMES`。

### 地图与通用接口

- Mod 地图分面从只识别 `-B`、`-C` 后缀扩展到 Everest 的前后缀规则，合并后保留 A 面 SID。原先调用 `maps.split_map_side_suffix()` 的地方可用 `levels.parse_mod_name(path.stem).local_side` 取得面别。
- 核对存档收集实体时使用运行时房间名，地图编辑和定位仍使用原始房间名。
- BinaryPacker 读取时处理房名冲突的参数由 `on_conflicts` 改名为 `on_conflict`。
- `Campaign` 构造时校验目录必须是 `Maps` 或其子目录。`resolve_campaign_refs()` 的匹配结果和缺失引用、`assemble_mod_levels()`、`assemble_vanilla_levels()` 及 `vanilla.load_maps()` 返回的集合由元组改为列表。
- `StrPath`、`TextFile`、`BinaryFile` 和 `AnyFile` 从 `berries.file_io` 移至 `berries.types`。`NonEmptyStr`、`DecimalInt` 和 `parse_decimal_int` 从 `berries.types` 移至 `berries.pydantic_types`。
- Dialog 的行、定义、命令、头像、引用和注释节点以及存档中的 `PersonalBests` 使用 `slots`，不能再直接附加任意新属性。

## 0.5.0 — 2026-12-09（内部版本）

### 存档与通用接口

- 通用文本读写从 `berries.text_doc.TextDocMixin` 迁至 `berries.text_doc_io.TextDocIOMixin`。移除通用存档基类 `Save`。自定义 Mod 存档继承 `ModSave` 来声明文件名所需的模块名，并按需使用 `XmlFile`、`YamlFile` 或自行实现读写。
- 通用文本读写接口的 `write()` 由返回 `None` 改为返回底层流的写入量。文本流按字符计数，二进制流按字节计数。
- `MainSave` 和 `ModBackupSave` 的 `fromstring()` 只接收文本，字节输入改用 `frombytes(data, encoding=None)`。XML 存档可通过 `tobytes(encoding)` 生成带匹配编码声明的字节。YAML 存档也区分 `fromstring()` 和 `frombytes()`，读取字节时默认识别 BOM。
- `CampaignProgress.tostring()`、`LevelProgress.tostring()` 和 `MapProgress.tostring()` 从返回字节改为返回 `str`。需要 UTF-8 字节时调用 `tostring().encode('utf-8')`，需要 XML 节点时调用 `to_xml()`。
- 移除地图面、章节和地图集的 `merge_*_progress()` 与 `overwrite_*_progress()` 快捷入口。改用对应的 `copy_*_progress(..., mode='merge')` 或 `copy_*_progress(..., mode='overwrite')`。
- 移除 `berries.containers`，派生键、身份和大小写折叠容器改从 `collex` 导入。

### 地图读取与编辑

- `berries.game.binmap` 中的 `BinMap` 和 `BinElement` 改为 `berries.game.map_data` 中的 `MapData` 和 `MapElement`。BinaryPacker 解析入口迁至 `berries.game.map_data.binary`。
- 移除 `Map.open_content()`。读取地图文件时，将 `with open_map_entry(map_file) as entry` 改为 `with map_file.open() as entry`。
- 新增 `MapData.transform()` 和 `MapElement.transform()`，支持编辑、删除及新增深层节点。新增 `BinMapFile`，可按原始房名查找、插入、替换和重命名房间。
- 地图名称解析和地图预览保留 Dialog 中显式留空的地图名，仅在缺少翻译时回退到路径名称。预览也保留调用方显式传入的空标题。

### Dialog 读写与编辑

- `berries.game.dialog` 改为包。原先的 `parse_dialog()`、`read_dialogs()` 和 `merge_dialogs()` 分别改用 `loads()`、`load_dir()` 和 `merge()`。`mode` 可选择原始定义、规范化文本、引用展开或清理后的展示文本。
- 新增多语言字典的类型别名 `Catalog` 和只读快照的类型别名 `FrozenCatalog`。
- 新增 `compose()` 和 `serialize()`，可保留注释、空白、命令拼法和重复定义并编辑文档节点。定义映射可用 `dump()` 和 `dumps()` 写出，`rename()` 和 `rename_many()` 会同步更新定义和引用。
- 原版与启用 Mod 的定义合并后再展开引用。遇到循环引用时，在闭环处显示 `[XXX]`，原先会抛出异常。清理后的展示文本默认用 LF 表示换行、FF 表示换页，原先两者都使用 LF。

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
