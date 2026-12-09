# Berries 更新日志

本文件记录 Berries 公共包的重要变更；Pist 应用的发布记录见 [Pist 更新日志](../pist/CHANGELOG.md)。0.3.0 起独立记录发布说明；更早的变更保留在仓库历史和 Pist 更新日志中。

## 未发布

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
