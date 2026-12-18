# 游戏数据

## 地图类型与来源

- `berries.game` 负责游戏文件、存档、Mod 和地图读取。启动或浏览列表时避免无条件解析所有 `.bin`，按需读取并缓存可安全复用的结果。
- 先读[路径与标识符比较语义](../../../docs/path-identity-semantics.md)对应类别。宿主路径、ZIP 内路径、虚拟资源和最终 SID 分开处理。检查实际目录项拼写、原始 ZIP 名称和扩展名，尤其在大小写不敏感的宿主上。已拼好的目标路径不能证明磁盘拼写。点前缀过滤属于内容发现，通用文件系统仍能枚举这些成员。
- `content.open_root()` 借出原生 `Path` 或 `ZipPath`，ZIP 子路径不得超出归档生命周期。`content.iter_map_files()` 使用 `find_exact_child()` 与可剪枝的 `walk()` 发现地图，相对目录每层算一次。核对同名文件与目录共存、单文件查询与完整索引选择一致、枚举失败的来源和部分结果。
- 只需文件身份时用 `ContentPath`，需要读取时用 `Map.open()` 或 `open_root()`。原版来源是 `content_dir`，`ModMap.mod` 只绑定物理包 `LocalMod`。`ScannedMod.map_files` 保存输入事实，Catalog 整合时构建地图。用 `catalog.mod_for(map_file)` 查询当前目录持有的扫描快照，核对覆盖前后来源、未加载包和原版地图。扫描时的语言范围看 `snapshot.dialogs`，物理包的 `mod.dialogs` 会独立加载。扫描 JSON 导出清单与诊断，不承诺还原有资源行为的对象。
- 先区分孤立文件候选和组装后的 Level。按最终 SID 和 side 查询进度。`LevelSide.A` 数值为 0，判断缺失用 `is None`。记录和大厅配置按 A/B/C 名称编解码，XML 另有 Normal/BSide/CSide 映射。

## Mod 扫描、Catalog 与应用策略

- Mod 文本可能使用非 UTF-8 编码。批量扫描遇到解码失败时，在界面或报告中给出可见警告，避免整批扫描中断。区分调用方的批处理策略和底层单包读取的错误契约。
- 修改 Mod 依赖、名单与启停管理前先读 [Everest 依赖加载语义](../../../docs/everest-dep-loading.md)及 [CLI 用法](../../../docs/berries-usage.md#管理本地-mod)。`ModManager` 读取包括禁用包在内的清单，PySAT 处理版本和文件约束，NoGraphs 展开请求涉及的依赖，加载结果以目录共用的 `resolve_mod_loading()` 为准。区分物理包、清单声明和已注册身份。启停默认预览，增删只分析，`--apply` 将计划差量应用到当时读取的黑名单并直接写回。用隔离的临时游戏目录验证无关编辑得到保留，并用扫描器回读。

- 管理扫描、完整扫描和禁用包名称查询共用清单回退规则。合法的空数组 `[]` 只保留物理包，不注册模块或加载资源。无清单或空文件直接使用 dummy，清单格式错误默认警告并回退，整包原有模块与依赖均不生效。包或文本读取失败默认抛出 `ModScanError`，显式传 `on_error` 并返回才跳过。CLI 的 `--skip-unreadable` 不跳过格式错误的包，`--allow-issues` 只控制加载诊断。测试同时核对虚拟身份、资源加载与物理名单。
- `DepGraph` 的声明查询保留原名、禁用包和同名候选。测试递归时区分模块与物理包，覆盖同包多个条目、重复声明、循环和缺失目标反查。影响分析独立于加载和求解，禁用按启用范围、移除按安装范围。`resolve()` 返回独立的 `ModPlan`，`enable()` 和新增预览中的 `ModEnablePlan` 保留已有启用包。启停差量只比较已有包，新文件与移除文件分别在增删结果中核对。
- `resolve`、`enable -r` 和 `add` 共享每次调用的 `max_cycle_rounds`（CLI 为 `--max-cycle-rounds`）。首轮和因必需依赖环或加载阻塞而重新选择的轮次均计入上限。验证替代候选、第三个包改变注册顺序、最后一轮成功与候选耗尽。达到上限时仍需回溯才报告 `ResolutionLimit`，不能通过 `--allow-issues` 写入名单。
- 管理页通过 `inspect()` 复用同一份加载结果。区分 `check()` 的启用问题和 `gaps()` 的全库缺口。对同名、同包、缺依赖和条件冲突分别验证来源、候选和实际加载的差异。`check --conflict` 只警告，`resolve --conflict` 是硬约束。自动禁用及常驻由调用方显式组合，不能静默丢弃用户目标。Mod 文件操作留给下游。
- `berries.game.mod_scan` 提供扫描器、快照、报告与诊断。`scan_manifests()` 返回包含禁用包的 `ModInventory`，`InstalledMod.is_archive` 记录物理来源。仅内容扫描报告可复用到 Catalog。`ModScanner.scan()` 管发现顺序、名单选择和内容读取，单包用 `read_mod()`。默认读取禁用包的 manifest，`include_disabled=True` 读取完整内容，`read_dialogs` 独立控制语言读取。Catalog 和地图浏览跳过禁用包元数据，保留文件名。进度通过 `on_progress` 通知，UI 不重写扫描循环。
- Manifest 元数据和依赖是不可变值，不能用相等的 metadata 折叠不同物理包。核对发现、启用、依赖满足、加载、覆盖与展示各阶段。自然排序、HeartSide 后置和作者候选启发式归 Pist，不能改变加载次序、地图身份或大厅归属。Collab 日志图标与引用读取归 `berries.game.collab`。
- `ModScanError` 保留来源、条目、阶段、禁用状态和原因。除 `MANIFEST` 默认警告外，其余阶段默认抛出。传入 `on_error` 时由回调接收诊断，正常返回后按阶段继续。名单配置错误不按单包跳过。忽略的 ZIP 路径走 `on_path_notice`，空白或多行 Collab ID 走 `on_collab_id_notice`，和读取恢复分开。回调异常直接传播。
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
