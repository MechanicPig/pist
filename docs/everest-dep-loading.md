# Everest 依赖加载语义与接口设计依据

## 范围

本次核对基于 Everest 源码提交 `790e3a54112c5a18f12e51b338ddeac2c6bfcd8e`，结论来自源码阅读、流程推导与合成包回归，未运行游戏验证。已实现的声明图、加载和启停方案见 [Berries 使用指南](berries-usage.md#管理本地-mod)。[deps.pyi](api_drafts/deps.pyi) 中的诊断子类与另一种加载结果表示仍是草案。

Berries 只按扫描输入、启用范围和引擎版本静态推演依赖加载，假定通过依赖检查的模块能正常加载。不执行 DLL，不模拟模块初始化失败、动态注册或卸载，也不处理 DLL 失败后资源已经扫描的运行时状态。

## 物理包与 metadata

启用和禁用作用于目录或 ZIP；依赖条件和同名身份作用于每条 metadata。同一包中的各条 metadata 按 manifest 顺序分别调用 `LoadModDelayed()`，因此允许部分加载，不能将包作为依赖加载的原子节点。

包内条目共用一次性资源扫描回调，首个通过加载检查的条目触发整个包的资源扫描；资源的 metadata 标签仍取 manifest 首条，不一定是触发扫描的条目。依赖判断不能因此只读取首条 metadata，资源顺序也不能简单使用包发现顺序。

源码：[ZIP 条目与共用回调](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L312-L340)、[目录包对应逻辑](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L391-L422)。

## 顺序与同名候选

Everest 分别排序 ZIP 路径和目录路径，先遍历 ZIP，再遍历目录。初次尝试先检查是否已有同名模块，再检查必需和可选依赖；未满足则加入延迟队列。模块注册后触发队列重试，每处理掉一个就从头重新检查。

同名候选不是选择最高版本，而是先注册的身份占位。较早发现的高版本如果等待依赖，可能输给较晚发现、能够立即加载的低版本。名称精确匹配，不按大小写折叠；`EverestCore` 有显式核心别名处理。manifest 的 `PostParse()` 还会处理旧 `API` 别名，并在没有核心必需依赖时补入当前核心 metadata；实现必须核对现有读取边界是否已完成这些步骤，不改写原始依赖声明图来冒充 manifest 输入事实。

延迟队列的同名检查发生在 `DependenciesLoaded()` 通过之后。因此，一个始终缺少必需依赖的延迟项，即使最终出现已加载的同名身份，也不能仅凭最终名称表将其改判成加载器已经跳过的重复项。

源码：[发现顺序与最终放宽阶段](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L179-L206)、[初次尝试](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L441-L474)、[延迟重试](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.cs#L680-L734)、[manifest 后处理](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Module/EverestModuleMetadata.cs#L101-L125)。

## 版本与可选依赖

现有 `Version.is_compatible_with()` 已采用 Everest 的版本规则，本次调研确认其依据，不新增另一套比较：已安装版本为 `0.0.*` 时总是满足；其余情况要求主版本相同，并按 minor、build、revision 判断不低于要求。版本字符串的 `-suffix` 不参与数值比较。

初始阶段会等待尚未加载的可选依赖；发现全部包后，允许同名模块未加载的可选依赖缺失，但已有同名模块且版本不兼容时仍阻塞。这意味着“存在禁用候选”不自动构成可选依赖问题。

可选声明 `EverestCore` 按 `Everest` 的版本判断兼容性，最终放宽缺失时按原名 `EverestCore` 检查是否已有模块注册。若引擎版本不兼容，只有在注册使用方时该原名仍未注册才可放行。同名普通模块可能反过来依赖使用方，因此不能仅凭两个包都在启用范围内判定冲突。`DepStatus.dependency.name` 保留原名，`DepStatus.name` 和 `current_version` 对应实际查询的引擎。

延迟处理还会递归检查可选依赖是否在等待队列中具有可加载的依赖链，尽量让它先加载。该辅助查找使用同名的首个延迟项，而不是选最高版本或遍历所有候选；实现优化不能悄悄改变这一选择。若一轮没有进展且出现这类等待，则关闭额外的顺序等待再试，但不会跳过 `DependenciesLoaded()` 的必需依赖或已加载版本兼容检查。

源码：[版本兼容及依赖查询](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L929-L1013)、[版本字符串解析](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Module/EverestModuleMetadata.cs#L48-L59)、[递归等待与打破等待](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.cs#L693-L762)。

## 循环不能脱离边类型和候选讨论

| 声明与前提 | 按源码推导的结果 |
| --- | --- |
| A、B 是唯一可用身份，彼此必需依赖，且没有预先加载的兼容身份 | 两者始终无法通过必需依赖检查，无法自行加载。 |
| A、B 彼此可选依赖，版本相互兼容 | 最终放宽缺失及额外顺序等待后，可以按延迟队列顺序加载。 |
| 依次发现 A₁、B、A₂，A₁ 必需依赖 B，B 必需依赖 A，A₂ 无额外依赖且满足 B 的版本要求 | A₂ 先加载，随后 B 加载，A₁ 最终因同名身份已加载而跳过；声明图虽含 A₁ 与 B 的环，最终加载关系不成环。 |

不提供公开的 `cycles()` 查询：强连通分量不等于具体循环路径，也不直接等于加载失败，当前没有独立调用需求。必需依赖构成且没有替代提供者的封闭环可以证明阻塞，但不能将所有候选分量或可选依赖环一律判为不可加载。

实现优先复现有序队列语义。反向依赖索引可用于减少无关重查，但不能改变等待项重新获得机会的先后顺序；是否采用优化依据测量决定，不将拓扑排序或强连通分量当作加载过程的替代。

## 已实现的加载与计划

`berries.game.mods.resolve_mod_loading()` 接受扫描顺序的启用包，可用 `builtin_versions` 按 `Celeste` 和 `Everest` 提供版本。加载结果按名称保存成功注册的 metadata 和物理来源，另列资源扫描顺序、已跳过的同名条目和未满足依赖的条目。目录组装也使用该过程。

`ModManager` 的启停单位是物理包。扫描使用 `ModScanner.scan_manifests()`，不读地图、Dialog 和 Collab ID。管理扫描、完整内容扫描和禁用包名称查询共用清单读取逻辑。缺少清单或文件为空时使用 dummy 元数据。合法的 YAML 空数组 `[]` 保留物理包，不提供模块，不触发资源扫描。外部清单只读取大小写匹配的字段名。版本数字只接受 ASCII 十进制数字，允许每一段的前后空白和前置加号。清单反序列化失败时记录警告，整包回退到一个 dummy 条目，保留物理包与资源，丢弃原清单中的全部模块身份和依赖。无法打开包、读取或解码文本时默认抛出 `ModScanError`，调用方可显式接收错误并跳过该包。底层 `LocalMod.read_manifest()` 仍直接读取原始声明。

Everest 的 [LoadZip](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L266-L350) 和 [LoadDir](https://github.com/EverestAPI/Everest/blob/790e3a54112c5a18f12e51b338ddeac2c6bfcd8e/Celeste.Mod.mm/Mod/Everest/Everest.Loader.cs#L367-L432) 在反序列化返回后才给 `multimetas` 赋值。若反序列化抛错，变量仍为空，加载器记录失败并使用 `0.0.0-dummy`。本机用安装版 `YamlHelper` 直接反序列化 `v1.1-IllusionBSide.zip` 中的清单，确认 `Version: 1` 触发版本构造异常。仅在内存中改成 `1.0` 后能得到原模块及 29 条依赖。此验证没有启动游戏，也没有改写 ZIP。

[PySAT](https://pysathq.github.io/docs/html/api/solvers.html) 的每个文件变量代表本次请求涉及的物理包。启用整个文件时必须满足其全部声明，任意两个同名提供者不能同时被选中。递归启用保留基准中的包，它们限制新候选，但未被目标请求的旧包不会自动拉入自己的缺失依赖。可选声明默认只约束已经选中的提供者。显式使用 `include_optional=True` 时还会递归要求已安装且版本兼容的可选依赖。

求解先验证约束能否同时成立。按目标顺序、声明顺序为实际需要的模块尝试可行的高版本，同版按发现顺序。[NoGraphs](https://nographs.readthedocs.io/en/latest/) 从目标遍历选定的必需关系，抽取需要启用的物理包。未使用分支里的额外包不进入名单。加载次序仍由 Everest 推演决定，不追求全局最少启停。

对已选的具体模块条目，标准库 `TopologicalSorter` 用于找出必需依赖环。每次只排除构成该环的物理文件组合，再让求解器重新选择，保留单个文件参与其他解的可能性。同包条目之间的加载依赖和可选依赖均不能简化成包级循环。

通过约束和必需依赖环检查后，按实际扫描顺序推演加载。增量启用时，逐条对照原启用范围的加载结果。只有本次请求涉及的阻塞条目和新阻塞的原有条目作为回溯起点。其余已有阻塞保留在诊断中，所在包仍可连接起点和能改变加载顺序的候选。若候选耗尽，返回首次加载失败的方案及其静态诊断。

加载阻塞后，求解器只排除本轮与阻塞有关的候选组合。以物理包为节点，同名提供者、必需和可选依赖的双方通过无向边相连。所有已安装版本都参与建图，因为未选中的版本可能附带其他模块，改变第三个包的注册顺序。引擎已满足的声明无需等待同名普通模块。与所有回溯起点都不连通的版本选择不参与此次排除，仍连通的选择保守保留。若阻塞范围内没有可变选择，直接返回加载诊断。

`resolve`、递归 `enable` 和 `add` 可通过 `max_cycle_rounds` 指定正整数上限，默认取 32 与清单中物理包数的较大值，新增预览包含待添加的包。首次选择和每次排除组合后的重新选择各算一轮，同轮内的 SAT 调用不单独计数。达到上限时若仍需回溯，返回 `ResolutionLimit`，表示尚未确定是否有解。

每个目标请求、依赖声明、固定文件、重名对、自定义规则和循环排除条件各有一个 SAT 假设标签。同一约束生成的全部子句共用标签。要求禁用相同一组文件的选择器共用一个排除约束，保留各自的请求来源。固定文件有独立的存在性变量，因而可以限制新候选，同时避免递归拉入未请求的旧包依赖。

严格求解失败后，`collect_conflict()` 按求解器给出的不可满足核心收集约束事实。`choose_relaxation()` 另外决定在诊断预览中暂时移除哪些标签，继续查找独立的缺失项。核心不保证最小，也不穷举所有失败原因。预览使用放宽后的约束，`resolution_issues` 非空时始终禁止写入或导出。静态加载问题仍由 `issues` 表达。

交互范围参考 [CeleMod 的管理逻辑](https://github.com/std-microblock/CeleMod/blob/ba287dfee50886c6a6965223f9ab2b9f36fb6f8a/src/celemod-ui/src/stores/manage.ts#L413-L558)。递归禁用按启用范围保留共享必需依赖，移除分析还保护禁用包的必需依赖。按完整的目标集合计算，支持多个包共同依赖同一包及菱形依赖。Berries 不应用 CeleMod 的分类、替代名称或配置档策略。可选依赖不会单独进入清理建议。

## 已实现的声明图与影响查询

`DepGraph(mods)` 和 `ModManager(mods)` 接受 `InstalledMod` 的可迭代对象，按输入顺序一次遍历建立索引。传入已有的 `DepGraph` 时直接复用该图，启停选择由各个管理器独立持有。`graph.mods` 和 `graph.by_name` 提供只读查询。`providers(name)` 按扫描顺序保留所有同名 `Provider`。`iter_dependencies(mod)` 可以接收构图时的包对象或精确模块名，包对象按实例核对来源。`iter_dependents(name)` 按声明中的名称反查。两种遍历默认只包含必需声明，`include_optional=True` 时也遍历可选声明。

- `DepDeclaration` 保存物理包、声明所属 metadata、依赖要求和可选性；它不是已连接到某个提供者的图边。`iter_dependencies(mod)` 和 `iter_dependents(name)` 均接受单个目标或一组目标，返回声明迭代器，`recursive` 控制递归。多目标查询共享同一次遍历的去重记录。
- 声明查询保留禁用包和重复候选。正向递归展开全部同名候选 metadata 的声明；反向递归继续查询声明者的 metadata 名称，两者均不扩展同包无关 metadata。按扫描及声明顺序深度优先遍历，防止循环，每处声明只返回一次；不同物理包中的相等声明不合并。它们都不表示最终的提供者绑定或安全启停方案。

`disable_impact()` 和 `removal_impact()` 在物理包范围内检查版本兼容与替代提供者。失去全部兼容提供者的包进入 `affected`。启用范围与安装范围各自保留仍被引用的依赖。仅对唯一可确认的依赖给出 `orphaned`。禁用计划与移除预览共用该分析，CLI 按操作类型展示建议。显式跳过的包既不提供模块也不保护依赖，调用方需自行评估分析范围是否完整。

## 加载结果与诊断

`ResolutionIssue` 只有 `ResolutionConflict` 和 `ResolutionLimit` 两种。每个不可满足核心对应一项 `ResolutionConflict`。CLI 逐项展示同一核心内无法同时满足的条件。

| 字段 | 约束来源 |
| --- | --- |
| `requirements` | `ModRequirement` 记录目标请求、依赖声明、排除项和固定文件。`name` 表示模块名，纯文件目标只有 `filename`。按模块禁用时同时保留请求名和匹配文件。`excluded` 标识禁用条件，`fixed` 标识参与冲突的已有启用文件。 |
| `duplicates` | `DuplicateProviders.left` 与 `right` 是两个重名的清单条目。 |
| `rules` | 求解时传入的 `ModConflict` 规则，每条规则按其标签收集一次。 |
| `cycles` | 每个 `ResolutionCycle.providers` 按使用方到必需依赖的方向记录具体条目，末项依赖首项。CLI 展示时补上回到首项的边。 |

例如请求 A 和 Other.zip 时，A 的一个候选被禁用，另一个候选与 Other.zip 同时提供 Shared。两个请求及禁用条件在同一项冲突的 `requirements` 中，Shared 的两个条目在 `duplicates` 中。需要列出 A 的所有候选时查询 `manager.graph.providers('A')`，增量启用前的状态可查 `manager.selection.enabled_set`。

`ModLoading.mods` 保存首次触发资源扫描的包顺序。`providers` 保存成功注册的条目，`metadata` 从同一注册表生成。每个 `Provider` 通过物理文件名和从零开始的清单条目序号区分来源。两个内容完全相同的条目也可以分别记录为已加载和重复跳过。

`ModCheck.issues` 中的 `DuplicateName` 表示重名跳过。`DepIssue` 的各子类保存真实声明及其可选性。`MissingDep` 表示无候选，`DisabledDep` 表示兼容候选均未启用，`IncompatibleDep` 表示已加载的版本不兼容或没有兼容候选。`BlockedDep` 表示已启用的兼容候选未能加载。只有沿未满足的必需依赖、经过已启用且版本兼容的候选可以回到同一条目时，才标记为 `CyclicDep`。允许缺失的可选依赖不生成问题。

## 验证重点

使用合成包覆盖同包部分加载、重复候选等待后被抢占、延迟项依赖未满足时的诊断、核心身份与别名、版本兼容边界、可选依赖缺失和不兼容、可选依赖相互等待以及重复候选打破声明环。验证资源顺序独立于发现顺序，且一个包只出现一次。无需为范围外的 DLL 加载失败增加模拟、模型或测试。
