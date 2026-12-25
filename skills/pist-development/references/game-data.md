# 游戏数据

## 地图类型与来源

- `berries.game` 负责游戏文件、存档、Mod 和地图读取。启动或浏览列表时避免无条件解析所有 `.bin`，按需读取并缓存可安全复用的结果。
- 先读[路径与标识符比较语义](../../../docs/path-identity-semantics.md)对应类别。宿主路径、ZIP 内路径、虚拟资源和最终 SID 分开处理。检查实际目录项拼写、原始 ZIP 名称和扩展名，尤其在大小写不敏感的宿主上。已拼好的目标路径不能证明磁盘拼写。点前缀过滤属于内容发现，通用文件系统仍能枚举这些成员。
- `content.open_root()` 借出原生 `Path` 或 `ZipPath`，ZIP 子路径不得超出归档生命周期。`content.iter_map_files()` 使用 `find_exact_child()` 与可剪枝的 `walk()` 发现地图，相对目录每层算一次。核对同名文件与目录共存、单文件查询与完整索引选择一致、枚举失败的来源和部分结果。
- 只需文件身份时用 `ContentPath`，需要读取时用 `Map.open()` 或 `open_root()`。原版来源是 `content_dir`，`ModMap.mod` 只绑定 Mod `LocalMod`。`ModSnapshot.map_files` 保存输入事实，Catalog 整合时构建地图。用 `catalog.mod_for(map_file)` 查询当前目录持有的扫描快照，核对覆盖前后来源、未加载的 Mod 和原版地图。扫描时的语言范围看 `snapshot.dialogs`，`mod.dialog_catalog()` 创建独立的惰性目录。用 `with mod.open() as reader` 复用打开的 Mod，`reader.read_dialogs()` 读取原始定义，`reader.iter_maps()` 在上下文内遍历。扫描 JSON 导出清单与诊断，不承诺还原有资源行为的对象。
- 先区分孤立文件候选和组装后的 Level。按最终 SID 和 side 查询进度。`LevelSide.A` 数值为 0，判断缺失用 `is None`。记录和大厅配置按 A/B/C 名称编解码，XML 另有 Normal/BSide/CSide 映射。

## Mod 扫描、Catalog 与应用策略

- 排查覆盖时区分资源顺序和模块注册顺序。修改加载策略时覆盖管理器派生、增量基准、求解回溯、地图目录和 Dialog 查询。保留磁盘发现顺序，避免把静态结果当作实际运行日志。
- Berries 命令位于 `berries.cli`。命令用法、输出说明和示例只维护在对应层级的 `--help` 中，改动后检查实际输出。命令只暴露库能力和直接的筛选、输出。游戏目录使用 `-g` / `--game-dir`，通过 `config set` 保存的默认值只补充未指定的选项。按[数据与运行目录](runtime.md#数据与运行目录)隔离测试环境，验证显式覆盖、清除、非法配置和 JSON 标准输出。按 SID 读组装后的地图，按文件读原始地图，区分房间原名和运行时名称、文件内地形和动态碰撞。
- 执行命令通过 `berries.cli.main`，直接使用解析器的测试仅检查参数绑定。公共参数类型集中在 `berries.cli.arguments`，十进制整数和可选枚举要验证小数、显式 `none` / `null` 与省略参数的差异。依赖加载结果的 Mod 命令共用扫描选项，核对 `inspect`、`roots` 和 `gaps --scope loaded` 在版本覆盖下的范围。

- `AssemblyInfo.from_game_dir()` 未检测到游戏程序集时返回 `None`。`AssemblyInfo.game_version` 始终是 `Version`，`has_mod_loader` 根据 `mod_loader_version` 是否为 `None` 判断加载器是否存在。已检测到但版本未知的组件使用 `DUMMY_VERSION`。依赖检查通过 `BuiltinVersions.from_game_dir()` 读取版本或通过 `BuiltinVersions.from_assembly()` 复用检测结果，排除占位版本并保留真实开发版。`GameInstallation.mod_loader` 在加载器版本未知时仍保留对象。不要用 Mods 目录是否存在判定安装状态。路径统一通过 `mods_dir(game_dir)` 定位，核对 `EverestXDGFlag`、原版残留和离线目录。验证版本时同时覆盖 `ModManager.from_game_dir()` 和 CLI 显式覆盖。核对 `CampaignCatalog.from_game_dir()` 重新检测、`from_installation()` 复用缓存（包括空结果）和两个入口复用扫描报告的行为。

- Mod 文本可能使用非 UTF-8 编码。批量扫描遇到解码失败时，在界面或报告中给出可见警告，避免整批扫描中断。区分调用方的批处理策略和底层单个 Mod 读取的错误契约。
- 修改 Mod 依赖、名单与启停管理前先读 [Everest 依赖加载语义](../../../docs/everest-dep-loading.md)及 [Mod 管理接口](../../../docs/berries-usage.md#管理本地-mod)。`ModManager` 读取包括禁用的 Mod 在内的清单，PySAT 处理版本和文件约束，NoGraphs 展开请求涉及的依赖，加载结果以目录共用的 `resolve_mod_loading()` 为准。区分 Mod、清单声明和已注册身份。启停默认预览，增删只分析，`--apply` 将计划差量应用到当时读取的黑名单并直接写回。用隔离的临时游戏目录验证无关编辑得到保留，并用扫描器回读。

- 管理扫描、完整扫描和禁用 Mod 的模块名查询共用清单回退规则。合法的空数组 `[]` 只保留 Mod，不注册模块或加载资源。无清单或空文件直接使用 dummy，清单格式错误默认警告并回退，整个 Mod 原有模块与依赖均不生效。打开 Mod 或读取文本失败默认抛出 `ModScanError`，显式传 `on_error` 并返回才跳过。CLI 的 `--skip-unreadable` 不跳过格式错误的 Mod，`--allow-issues` 只控制加载诊断。测试同时核对虚拟身份、资源加载与物理名单。
- `DepGraph` 的声明查询保留原名、禁用的 Mod 和同名候选。用 `manager.graph` 直接查询，按 Mod 反查时传入 `mod.module_names`。区分 `DepDecl.spec` 的原始声明和 `Dependency.name` 的有效名称。测试递归时区分模块与 Mod，覆盖同一 Mod 下多个模块、重复声明、循环和缺失目标反查。影响分析独立于加载和求解，禁用按启用范围、移除按安装范围。所有变更计划都继承 `ModPlan`。启停、移除和影响查询用精确的 Mod 文件名或目录名。`resolve()` 默认独立求解，`resolve(incremental=True)`、`enable()` 和 `add()` 保留已启用的 Mod。验证递归启用时目标 Mod 不被同名提供者替代，按模块名选择版本由求解接口负责。启停差量只比较前后都存在的 Mod，新文件与移除文件分别在 `added` 和 `removed` 中核对。
- `ModManager.with_added()` 扩展库存，新增 Mod 默认禁用，可继续独立求解。它和 `ModManager.add()` 均接受单个或混合的 `Path` 与 `ModInfo`。只对路径读取磁盘，直接复用传入对象的清单和来源类型。验证重名时同时覆盖已占用目录项、保留名称和同批输入，区分已安装但读取失败的 Mod 与本次读取失败后跳过的新增 Mod。
- `resolve`、`enable -r` 和 `add` 共享每次调用的 `max_cycle_rounds`（CLI 为 `--max-cycle-rounds`）。首轮和因必需依赖环或加载阻塞而重新选择的轮次均计入上限。验证替代候选、第三个 Mod 改变注册顺序、最后一轮成功与候选耗尽。达到上限时仍需回溯才报告 `ResolutionLimit`，不能通过 `--allow-issues` 写入名单。
- 管理页通过 `inspect()` 复用同一份加载结果。区分 `check()` 的启用问题和 `gaps()` 的全库缺口。对同名模块、同一 Mod 内多个模块、缺依赖和条件冲突分别验证来源、候选和实际加载的差异。CLI 依赖查询保留 `--name` 和 `--file` 的混合顺序。求解先展开 `targets`（模块名或 `ModuleSpec`），再展开 `keep_enabled`。`--name`、`--file`、`--exclude` 分别对应 `targets`、`keep_enabled`、`keep_disabled`。文件约束只接受精确文件名，调用方可用 `graph.providers(name)` 查询候选并自行选择 Mod。`--conflict A B` 按模块名指定冲突，Python 的 `ModConflictRule` 还可用 `ModuleSpec` 限定版本。规则在 `check` 中只警告，在 `resolve`、`enable -r` 和 `add` 中是硬约束。自动禁用及常驻由调用方显式组合，不能静默丢弃用户目标。Mod 文件操作留给下游。
- `berries.game.mods.scanner` 提供扫描器、快照、报告与诊断。`scan_manifests()` 返回包含禁用的 Mod 的 `ModInventory`。只读一个 Mod 无需游戏目录，只读清单用 `ModScanner().read_mod_info(path)`，返回的 `ModInfo` 同样适用于安装前预览，`is_archive` 记录物理来源。仅内容扫描报告可复用到 Catalog。`scan(selection=plan.selection)` 和 `scan_manifests(selection=...)` 可按内存选择扫描已安装的 Mod，不读写名单。`ModScanner.scan()` 管发现顺序、名单选择和内容读取，单个 Mod 的内容扫描用 `read_mod_snapshot()`。默认读取禁用的 Mod 的 manifest，`include_disabled=True` 读取完整内容，`read_dialogs` 独立控制语言读取。Catalog 和地图浏览跳过禁用的 Mod 元数据，保留文件名。进度通过 `on_progress` 通知，UI 不重写扫描循环。
- Manifest 元数据和依赖是不可变值，不能用相等的 metadata 折叠不同 Mod。核对发现、启用、依赖满足、加载、覆盖与展示各阶段。自然排序、HeartSide 后置和作者候选启发式归 Pist，不能改变加载次序、地图身份或大厅归属。Collab 日志图标与引用读取归 `berries.game.collab`。
- `ModScanError` 保留来源、条目、阶段、禁用状态和原因。除 `MANIFEST` 默认警告外，其余阶段默认抛出。传入 `on_error` 时由回调接收诊断，正常返回后按阶段继续。名单配置错误不能按 Mod 跳过。忽略的 ZIP 路径走 `on_path_notice`，空白或多行 Collab ID 走 `on_collab_id_warning`，和读取恢复分开。回调异常直接传播。
- `CampaignCatalog.issues` 保存依赖、保留 LevelSet 冲突和隐藏规则等结构化问题。Pist 用 `pist.mod_scan` 和 `pist.campaign_catalog` 组合扫描、Dialog 诊断及展示文案，`CatalogLoadResult` 持有目录和诊断。改入口同时检查 `GameInstallation`、CLI、预扫描复用及测试替换点。涉及语言范围和覆盖先读 [Dialog](dialog.md)。

## BinaryPacker 解析与解码

- BinaryPacker 的解析、跳过和树遍历不得依赖 Python 调用栈容量；按声明的嵌套与元素数量限制处理，并以 `BadMapBin` 报告越界或截断。深度默认限制为 32 层（包含根节点），优先使用解析函数的 `max_depth`，其次使用 `BERRIES_MAX_MAP_DEPTH`；配置须为正整数。元数据的显式提前返回仍不验证未读取的后续 payload。
- BinaryPacker 的长度前缀字符串遵循游戏 `BinaryReader` 的 UTF-8 替换行为，异常须发出携带位置和原始字节的警告；地图浏览须将警告保留到消息入口，不因字符串解码拒绝整张地图。RLE 文本按游戏逐字节转字符，不当作 UTF-8；不得为修复显示静默猜测其他编码，也不得放松截断、长度和结构校验。
- 区分整树读写和 [BIN 房间编辑](../../../docs/berries-usage.md#读写和编辑地图-bin)。`BinMapFile` 打开时取字节快照，首次访问 rooms 才建索引，取具体房间才解码。改写时检查未触及的区段、冲突处理、写后继续编辑及关闭后的访问。不要套用存档的一次性文档约定。

## 收集品实例与完成状态

- `berries.entities` 和 `berries.map_entrances` 维护可复用的地图解释规则。Pist 的个人实体统计在 `pist.entity_stats`，审计在 `pist.entities.audit`。实体规则须依据明确的实体 ID 和属性条件，禁止只凭名称、前缀或显示文本推断。保留属性未写入与显式写入默认值的差异。
- 全收集判定须核对当前规则确认的红莓、月莓实例 ID，不以存档收集总数抵消缺失实例；无法确认 ID 或所需实例的 ID 在实际地图实体中重复时不得自动判定全收集。重复检查不限于单个类别，也须考虑未知或不参与统计的实体；单个实体被多个统计规则投影不等于多个实体重复。记录编辑发现重复 ID 时，须通过运行时警告展示地图与异常 ID，不得只静默改变完成状态。

## 归档 Lua 分析

维护 [Loenn 休眠子系统](../../../docs/module-ownership.md#休眠子系统)时分开处理静态 Lua 解析和求值。解析尽量兼容 Loenn 接受的语法，求值仅接受可证明的静态结果。遇到未知值时保留文件和表中其他可确定的部分。
