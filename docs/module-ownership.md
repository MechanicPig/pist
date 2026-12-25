# 模块归属与依赖边界

本文记录 workspace 中两个发行项目的模块归属。依赖方向只能由 Pist 应用指向 Berries 公共包。

仓库根目录仅管理 workspace 与开发工具。公共包位于 `berries/src/berries/`，个人应用位于 `pist/src/pist/`；两个项目各自维护发行配置与包内资源。

公共能力测试归 `berries/tests/`，应用工作流测试归 `pist/tests/`。根目录 `tests/test_arch.py` 验证仓库级架构约束；两包复用的测试工厂及辅助工具位于 `tests/test_support/`，扫描测试的合成 Mod 数据位于 `berries/tests/data/`，不纳入任何发行包。测试目录不作为同名 Python 包导入；使用 pytest 默认导入模式时，跨目录测试文件名须保持唯一。Berries 测试应能在没有 Pist、Textual 及 keyring 的环境中独立运行。

### 验证边界与性能约束

[CI](../.github/workflows/ci.yaml) 已在独立环境中验证 Berries 不依赖 Pist、Textual 或 keyring，并验证最小 wheel 安装与包内资源可用。这些检查与 pytest 中的静态架构断言互补；审查时须区分未找到覆盖、本次未执行和已经存在的其他验证机制。

ZIP 遍历测试保护成员枚举的工作量，而不固定 `walk()` 是否通过 `iterdir()` 或其他缓存查询实现：首次多层遍历不得为每个目录重新扫描整个归档，成员访问量应受条目数的线性上界约束；同一打开归档的重复遍历不应重新枚举成员或重建完整索引，并应保持输出一致。常规 CI 不使用精确耗时作为这一约束的判据。

loopback 预览的 HTTP 集成测试使用共享辅助工具约束启动与请求总等待时间，启动提前失败时传播原始异常，并在任何断言失败或超时后取消、等待后台任务，避免测试挂起或泄漏监听端口。

## 公共 Celeste 能力

`berries.types` 只依赖标准库，集中定义路径和文件流等通用别名。文件读写操作由 `berries.file_io` 提供。`berries.pydantic_types` 定义跨领域复用的校验类型，如 `NonEmptyStr` 和 `DecimalInt`。`berries.model_behavior` 提供按字段控制比较和复制的 `FieldModel`。具体领域的别名和模型留在对应模块。

- `berries.game.installation` 提供只读安装对象，缓存程序集检测结果，并提供原版内容、Mod 加载器和存档的访问入口。
- `berries.game.*`：游戏、Mod、存档、Campaign、Level、Map 与 Collab 事实读取；
- `berries.game.map_data`：内存地图树、BinaryPacker 编解码和地图资源读取，供布局解释、实体统计及 Collab 日志共用；
- `berries.entities.rules`、`berries.entities.classification` 提供规则模型、匹配与实体分类，`berries.entities.config` 读取并合并指定规则层，`berries.entities.serialization` 输出 TOML。
- `berries.map_layout`、`berries.map_entrances`：客观地图布局与入口识别；
- `berries.gamebanana`：外部投稿元数据查询；
- `berries.map_preview`：只读 loopback 地图预览，以及可组合的会话、地图导航与基础画布能力；

公共模块不得导入下述个人应用或审计模块。

### 原版事实与 Everest 生效内容

公共包内部保留一条更细的单向依赖边界：

```text
Celeste 原版格式与磁盘事实
              ↓
Everest 激活、覆盖与 Mod 组合语义
```

`game.content`、`game.vanilla`、地图二进制格式和原生存档读取属于基础层。`game.version` 定义版本值及兼容性，`game.assemblies` 静态读取游戏程序集中的版本。`game.mods` 以及基于加载顺序构建 Campaign 目录的能力建立在基础层之上。共享的 Map、Level 等领域模型不因内容来源而复制。

`game.content` 定义虚拟路径、资源目录名和校验规则，负责打开内容根、配置 `filesystem.ZipFileSystem` 的 Everest 成员选择规则和发现地图及 Dialog 文件。语言文件保留 ZIP 中的资源注册顺序。`game.dialog_keys` 将 SID、地图文件路径和地图集目录转换为查询键。`game.dialog` 负责 Dialog 格式的读写、编辑、合并和求值，使用 `filesystem` 提供的读取能力和诊断位置，不依赖其他 `game` 模块或具体 ZIP 后端。

`game.mods.LocalMod` 和 `game.vanilla.VanillaContent` 是可独立访问的资源来源。`LocalMod.open()` 立即打开 Mod，返回的 `ModReader` 持有文件系统，在同一会话内读取清单、合集标识、地图路径和 Dialog，退出上下文或调用 `close()` 时释放资源。两种来源的 `dialog_catalog()` 每次创建独立的惰性目录。合并已有目录时，`game.dialog.Catalog` 共享来源的原始定义缓存，每个视图独立求值。

`game.mods.scanner` 负责发现 Mod、应用启用规则、报告扫描进度与诊断。扫描器通过 `ModReader` 读取 Mod 内容，决定清单回退与读取失败后的恢复策略。`ModInfo` 关联一个 `LocalMod`，保存扫描时取得的清单与物理来源类型。`ModSnapshot` 额外保存 Collab ID、地图路径与原始 Dialog。`CampaignCatalog.dialogs` 由实际参与加载的来源快照组成。

`game.dialog_sources` 组合原版、Mod 扫描和加载推演，按来源和行号追踪指定语言中的覆盖。它通过 `ModScanner.iter_mod_data()` 在同一次打开中读取清单与所需资源。`game.dialog` 负责解析单个文本的重复定义与跨来源求值，保持独立于 Mod 管理和游戏安装。

`game.mods.manifest` 定义清单模型和 YAML 解析，`inventory` 保存安装快照，`selection` 表达启用范围及差量，`lists` 处理名单格式。名单读写只依赖选择模型。上层能力按依赖方向分为三个子包。

- `dependencies` 索引声明、解释依赖、推演加载并诊断问题，提供影响分析和自定义冲突匹配。地图目录、Dialog 溯源和管理命令共用 `resolve_mod_loading()` 和[加载策略](berries-usage.md#加载顺序和自定义策略)，依赖分析可独立于求解器使用。
- `resolution` 将业务约束编码为 SAT 子句，选择候选并用加载推演验证，保留冲突来源。
- `management` 通过 `ModManager` 组合查询、检查、求解、启停与增删预览，`ModView` 按清单条目展示依赖状态。

`berries.cli` 负责命令解析、默认参数、结果展示和显式写入。`cli.mods` 复用 Mod 管理与查询接口，`cli.maps` 复用地图目录、地图树和房间几何。库代码不依赖 CLI 或 Cyclopts。下载、安装、替换和卸载由使用方负责，`GameInstallation` 保持只读。

`CampaignCatalog.from_game_dir()` 新建 `GameInstallation` 并委托给 `CampaignCatalog.from_installation()`。后者复用安装对象的程序集检测结果，扫描启用的 Mod、读取原版地图与 Dialog，并协调依赖解析、内容覆盖和地图集组装。目录的 `issues` 保留结构化加载问题，扫描和原版 Dialog 读取失败分别由 `on_scan_error` 与 `on_error` 处理，默认抛出。Pist 将诊断与目录组合成 `CatalogLoadResult`。进度式扫描的调用方可显式传入同一游戏目录的 `scan_report`，避免重复扫描。原始输入组装仅作为内部实现，不提供公共 `from_mods()` 入口。`MapHiderRules` 的默认声明随 Berries 发布，动态目标来自游戏安装目录中的 Helper 设置，不读取 Pist 个人配置。替代规则须由调用方显式提供。

这条边界用于约束依赖和测试，不代表面向两类用户提供两个并列产品。首版不拆分单独的原版发行包，也不增加 `VanillaInstallation` 一类稳定入口。`CampaignCatalog` 表达游戏实际生效的内容。没有启用 Mod 时，其结果自然退化为原版目录。只有出现真实的纯原版消费者后，才重新评估是否公开专用入口。

`CollabHubCampaign` 与 `CollabSubCampaign` 是 `ModCampaign` 的兄弟类型：前者表示合集的 `0-Lobbies` 地图集，后者表示其余合集 LevelSet，包括 Gym 等目录；两者均持有必填的 `collab_id`。具体大厅身份仍由 `Level.is_lobby` 表达，Hub 地图集中的序章不因此成为大厅。子地图集在常规选图入口隐藏遵循 CollabUtils2 的游戏行为，不能仅视为 Pist 的展示策略。

## 个人记录应用

- `pist.entity_stats`：个人实体统计；`pist.records.models`、`pist.records.entities`：记录模型、构建合并与地图统计投影；
- `pist/data`：随个人应用版本控制的统计规则、表格字段配置等应用数据；不属于公共规则库，也不包含归档子系统资源；
- `pist.routes.models`、`pist.routes.store`：个人路线模型与持久化；
- `pist.map_preview`：组合 Berries 基础能力的地图预览，附加路线编辑、实体屏蔽及初见统计；
- `pist.records.schema`、`pist.records.store`：逐列记录存储、远端确认基准与读取快照；`pist.data_stores` 负责应用组装；
- `pist.catalog_cache`：地图浏览器使用的、可丢弃且可重建的 Collab 扫描缓存；
- `pist.catalog_fingerprint`：上述缓存使用的物理文件与 ZIP 条目签名，不属于公共内容接口或地图身份；
- `pist.records.fields`、`pist.smartsheet.fields`：明确的记录字段映射与表格协议校验；
- `pist.records.sync` 负责远端核对、冲突检测与写入响应确认，不依赖 UI。在线测试另行回读实际保存结果。
- `pist.records.lock`：同一数据目录的跨进程记录写入锁；
- `pist.smartsheet.models`、`pist.smartsheet.client`：腾讯表格协议模型与 HTTP 边界，不依赖个人记录；
- `pist.smartsheet.encoding`、`pist.smartsheet.fields`、`pist.smartsheet.report`：个人记录的单元格转换、字段契约与检查报告；
- `pist.credentials`：凭据模型与存储、系统后端选择及 Windows 后端适配；
- `pist.timing`、`pist.logging_setup`：运行时性能计时、阶段关联和日志配置；通过 Berries 的可选观察接口取得解码、缓存及网络事件；
- `pist.ui.maps`：个人记录工作流。

地图浏览的 CLI 启动阶段负责扫描、构建 `CampaignCatalog` 和读取选定存档，再注入 `browse_maps()`。`browse_maps()` 在记录写锁内创建 `DataStores`，优先使用已传入的设置，缺省时从指定的设置存储读取或采用默认值。`MapBrowserApp` 直接接收目录、数据库服务与内存设置，构造时不读取配置或初始化数据库。直接构造时只传 `settings_store` 会使用默认展示设置，存储仅用于后续更改。扫描报告只在扫描器与 Catalog 的构建阶段传递，不作为浏览器依赖。

记录领域集中在 `pist.records`，调用方直接从职责所属子模块导入；包入口不提前加载统计、存储或网络边界。

## 实体审计应用

- `pist.entities.config` 发现并保存本地覆盖，`pist.entities.maintenance` 显式维护共享规则库。
- `pist.entities.audit`：审计数据库与证据模型；
- 审计库按完整属性、地图元数据和来源增量积累知识，人工结论独立保存；不保留报告或扫描批次层，JSON 报告仅作为导入格式。地图浏览发现实际存在的待审查组合时先收录，再提示审查，不自动确认类别。
- 审计候选列表标记“未完全覆盖”的实体；刷新时提示补审，但允许忽略提示继续预览并替换完整生成规则层，不针对已有规则特殊处理。
- `pist.ui.entities`：审计交互、规则维护和 occurrence 预览。

审计应用可以使用公共分类和预览能力，但公共模块不得读取审计数据库或导入审计 UI。

## 地图预览的组合边界

`berries.map_preview.server.MapPreview` 和 `pist.map_preview.server.MapPreview` 不互相继承。两者组合使用 `PreviewSession` 管理 loopback 服务和浏览器生命周期，使用 `PreviewAssets` 加载页面、共享绘制模块及图片，使用 `PreviewNavigation` 解析入口目标并维护地图历史。各自的页面通过组合共享的 JavaScript `MapCanvas` 完成瓦片、图片、重生点绘制和视野适配。

Pist 保留自己的编辑协议、页面交互和个人数据叠加；公共能力不读取路线数据库、个人统计规则或表格字段。基础画布模块由 Berries 提供，Pist 不复制一份静态实现。

## 休眠子系统

`pist.archive.loenn` 的 Loenn 静态分析、求值代码及内置模板 `builtin_templates.toml` 随仓库保留，以便活动模块的接口变化时同步维护。源码包和 wheel 均排除该目录。`luaparser` 由仓库的 `loenn` 依赖组提供，`dev` 组包含它以运行归档测试。活动代码不得依赖归档模块或其中的资源。
