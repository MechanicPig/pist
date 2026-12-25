# Berries 使用指南

以下示例在仓库中通过 `uv run --package berries python ...` 执行，不依赖 Pist 的记录数据库、表格配置或 UI。入口参数使用 `pathlib.Path`；游戏目录指包含 `Content/` 的 Celeste 安装目录，而不是 `Mods/`。

初次使用可先读 [Berries 领域概念](domain-concepts.md)，了解 Mod、模块、地图集、关卡与分面的关系。

## 接口层次

根包导出是常用入口的集合，不是所有可复用能力的清单；子模块按以下边界使用：

| 层次 | 接口与职责 |
| --- | --- |
| 公共读取与解释 | GameInstallation、LocalMod、VanillaContent、CampaignCatalog、Map/Level/Campaign、Localizer、存档 Reader、规则模型与分类、MapLayout、MapPreview。GameBananaClient 只承诺经 WEGFan 按模块名查询，不是完整 GameBanana API。 |
| 公开底层事实 | MapData/MapElement、FSPath/ContentPath、精确规则和结构化诊断。支持自定义检查器；调用方须遵守身份、可变性和资源所有权约定。Enders 原始映射保留协议键，不保证可无歧义地还原 SID 与 side。 |
| 高级预览扩展 | PreviewNavigation 的页面历史与目标加载、PreviewAssets 的资源选择、PreviewSession 的短期 loopback 会话可供应用组合。 |
| 内部传输与实现 | 预览 HTTP 路由、JSON 字段及请求响应模型（包括 OpenMapReq、EntranceResp 和 entrances() 的序列化适配）、WEGFan 搜索 envelope、ZIP 私有索引缓存、下划线符号。不因可以导入而承诺兼容；前后端或仓库内消费者须同步调整。 |

高级预览扩展仍使用随包提供的浏览器模块与会话机制，不是任意第三方前端的稳定 REST 协议。当前 MapPreview.preview() 会打开浏览器并等待退出；PreviewSession.run() 同样拥有服务和浏览器的生命周期，close() 请求结束等待，run() 退出时释放服务。当前没有独立的 start/URL/close 嵌入契约，不建议应用访问私有 runner 或 socket 来模拟该接口。

向用户显示异常时可用 `berries.utils.format_error(error)`，按顺序输出当前异常的正文和 `add_note()` 附加的备注，省略异常类型、调用栈和异常链。若已整理好展示文案，使用 `format_error(error, message=summary)` 保留备注并替换正文。

命令行用法见 `berries --help` 和各级子命令的 `--help`。从 Python 调用 `berries.cli.main(argv)` 时，参数列表从子命令开始，参数解析失败会抛出 `SystemExit(2)`。

## 管理本地 Mod

一个 **Mod** 对应 `Mods` 下的一个 ZIP 或目录，是启停和增删预览的单位。每个 Mod 的清单（Manifest）可以声明多个**模块（Module）**。模块有各自的名称、版本和依赖，按清单条目分别判断能否加载。

例如 `Tools.zip` 声明了 `Helper` 和 `Extra` 两个模块。`manager.enable("Tools.zip")` 启用整个 Mod，`manager.resolve("Helper")` 允许求解器在所有提供 `Helper` 的 Mod 中选择。即使 `Tools.zip` 已启用，`Extra` 仍可能因为缺少依赖而未加载。

```python
from pathlib import Path

from berries.game.mods import ModManager
from berries.game.mods.dependencies import BuiltinVersions
from berries.game.version import Version

manager = ModManager.from_game_dir(
    Path('D:/Games/Celeste'),
    builtin_versions=BuiltinVersions(mod_loader=Version(1, 6000, 0)),
)
for item in manager.graph.iter_dependents('Helper', recursive=True):
    print(item.provider.filename, item.metadata.name, item.spec.name)
print(manager.removal_impact('Example.zip').orphaned)
plan = manager.resolve(['Example'])
print(plan.resolution_issues, plan.issues)
if plan.can_apply():
    print(plan.selection.enabled, plan.selection.disabled)
print(manager.disable('Example.zip', recursive=True).changes.to_disable)
```

| 入口 | 结果 | 主要用途 |
| --- | --- | --- |
| `manager.selection` | `ModSelection` | 快照的启用与禁用文件名，读取时无需推演加载。 |
| `inspect()` | `ModView` | 一次加载检查，复用模块行、清单条目、候选、依赖状态和反向引用索引。 |
| `check()` | `ModCheck` | `selection` 对应受检范围，`loading` 保存本次静态加载结果，`issues` 结合安装清单解释问题。 |
| `resolve()` | `ModResolvePlan` | `selection` 是求解得到的完整目标名单。`resolution_issues` 记录求解冲突或轮数超限，`issues` 只记录静态加载问题。 |
| `enable()` | `ModEnablePlan` | 在当前选择上增量启用，保留所有已启用的 Mod。 |
| `disable()` | `ModDisablePlan` | 在启停计划上增加 `impact`，只考虑已启用的 Mod。 |
| `disable_impact()`、`removal_impact()` | `DepImpact` | 返回受影响的依赖者 `affected` 和失去使用者的依赖 `orphaned`。移除分析还考虑禁用的 Mod。 |
| `add()` | `ModAddition` | 继承 `ModEnablePlan`，`added` 列出拟添加文件，`selection` 和 `loading` 对应扩展后的清单。 |
| `with_added()` | `ModManager` | 扩展库存，新增 Mod 初始禁用，原有开关保持不变。可以继续查询、启停或求解。 |
| `remove()` | `ModRemoval` | 继承 `ModDisablePlan`，`removed` 列出拟移除文件，`impact` 考虑全部已安装的 Mod，加载检查只针对剩余 Mod。 |

五种变更结果都继承 `ModPlan`，可直接用作 `ModCheck`。从 `plan.selection`、`plan.loading` 和 `plan.issues` 读取启用范围、加载结果和诊断。每份结果保留对应的 `graph` 和 `builtin_versions`，首次访问 `issues` 时计算并缓存诊断。`check.inspect()` 和 `plan.inspect()` 直接复用加载结果，例如 `manager.remove('Helper.zip').inspect().gaps()` 按移除后的库存查询缺口。`plan.changes` 只包含前后都存在的文件的开关变化。

`plan.can_apply()` 检查计划是否通过求解和静态加载检查。`allow_issues=True` 只放行加载问题。增删预览不会写入、移动或删除文件，也不保证文件可以实际安装或删除。

`manager.add(info)` 直接使用 `ModInfo` 或 `ModSnapshot` 中的清单和来源类型，不重新打开 Mod。要按磁盘当前内容预览，传入 `manager.add(info.path)`。也可用 `manager.add([info, Path('D:/Downloads/Helper.zip')])` 一次预览多个 Mod。只有路径输入会触发读取和 `on_error`，两种输入都检查目标文件名是否已占用或在本批次重复。

`add()` 和 `with_added()` 保留已有 Mod 的相对顺序。原库存符合扫描顺序时，新 Mod 按 ZIP 在前、目录在后、各组内按文件名排序的规则插入。手工构造的库存若采用其他顺序，新 Mod 按输入顺序追加。空输入或全部跳过时复用原依赖图。

要预览已安装的 Mod 在另一份名单下的地图，可以让扫描器直接采用内存中的选择。

```python
from berries.game.campaigns import CampaignCatalog
from berries.game.mods import ModManager, ModScanner

scanner = ModScanner(game_dir)
plan = ModManager.from_game_dir(game_dir).resolve('Example')
if plan.can_apply():
    report = scanner.scan(selection=plan.selection, read_disabled_metadata=False)
    catalog = CampaignCatalog.from_game_dir(game_dir, scan_report=report)
```

`scan()`、`scan_manifests()` 和 `ModLoaderInstallation.scan_mods()` 的 `selection` 只覆盖本次调用，不读写磁盘名单。按当前发现顺序启用 `selection.enabled` 中的精确文件名，未选中的 Mod 按禁用处理。缺少选中的文件或同一文件同时被启用和禁用时会报错。内容来自游戏目录，尚未安装的新增 Mod 可先用 `plan.inspect()` 检查依赖。

`add()`、`enable(recursive=True)` 和 `resolve()` 都支持 `keep_disabled`、`conflicts`、`include_optional` 与 `max_cycle_rounds`。若只想把新 Mod 加入候选，可用 `manager.with_added(info).resolve('Example')`，由求解器选择是否启用它。省略轮数或传 `None` 时使用默认上限。若 `plan.resolution_issues` 中出现 `ResolutionLimit(rounds)`，`rounds` 表示已尝试的轮数，当前方案仅供诊断。

通过 `manager.graph` 查询依赖声明。`graph.iter_dependencies(mod)` 接受模块名或构图时的 `ModInfo`。按模块名查询会遍历所有同名候选，传入 `ModInfo` 时只看这个 Mod 声明的模块。`graph.iter_dependents(name)` 接受模块名，即使没有 Mod 提供该模块也可反查。两个方法都支持一次传入多个目标，返回 `DepDecl` 迭代器。

```python
graph = manager.graph
mod = graph.mods['Example.zip']
for decl in graph.iter_dependencies(mod):
    print(decl.provider.name, decl.spec.name, decl.optional)
for decl in graph.iter_dependents(mod.module_names):
    print(decl.provider.filename, decl.spec.name)
```

同一声明方对同名依赖的版本和可选性都相同时，查询只返回第一条。例如必需依赖 `Helper 1.2-preview` 和 `Helper 1.2` 合并，`Helper 1.2.0` 和可选的 `Helper 1.2` 各自保留。需要逐条检查原文时，读取 `ModuleMeta.dependencies` 和 `ModuleMeta.optional_dependencies`。

`ModSelection.enabled` 和 `disabled` 按发现顺序保存文件名，供加载和导出使用。`enabled_set` 和 `disabled_set` 按需生成并复用 `frozenset`，用于成员判断和集合运算。

`ModSelection.changes_from(previous)` 只比较两次清单中都存在的 Mod。迁移旧调用时，完整名单改读 `plan.selection.enabled` 与 `plan.selection.disabled`，开关变化改读 `plan.changes.to_enable` 与 `plan.changes.to_disable`。只查询依赖关系和增删影响时可直接调用相应查询，不会执行版本求解或加载推演。

`update_list()` 接收名单原始字节，返回更新后的字节，由调用方决定是否写回。`add` 和 `remove` 均接受单个文件名或文件名的可迭代对象。先移除全部匹配行，再按输入顺序追加尚未列出的文件名，保留 UTF-8 BOM、注释、空行和无关条目的原文。若结果以文件名中的 U+FEFF 开头，`encode_list()` 会补上 UTF-8 BOM，确保回读时保留首字符。

```python
from berries.game.mods.lists import update_list

changes = plan.changes
blacklist = update_list(blacklist, add=changes.to_disable, remove=changes.to_enable)
whitelist = update_list(whitelist, add=changes.to_enable, remove=changes.to_disable)
```

按目标名单选择对应的调用。只有启用 `WhitelistFullOverride` 且提供白名单时，白名单才独立决定启用范围。默认模式下，从白名单移除文件后，仍需按黑名单判断它是否启用。

`ModInventory.occupied_filenames` 保存扫描时 `Mods` 下所有目录项的名称，新增预览按宿主文件系统的路径语义检查重名，并保留 `Cache` 和 `blacklist.txt`。`ModInventory.skipped_filenames` 和 `ModManager.skipped_filenames` 只保存读取失败后跳过的 Mod 文件名，这些 Mod 不参与依赖解析。

`plan.resolution_issues` 中的每一项都是一组无法同时满足的约束（`ResolutionConflict`）或求解轮数超限（`ResolutionLimit`）。冲突的 `rules` 保留求解时传入的原始规则对象，`cycles` 记录必需依赖环。目标、依赖和固定文件保存在 `requirements`，重名双方保存在 `duplicates`。候选和启用基准分别从 `manager.graph.providers(name)` 和 `manager.selection` 查询。详见[加载结果与诊断](everest-dep-loading.md#加载结果与诊断)。

`ModManager.from_game_dir()` 和 `manager.add()` 默认记录清单格式警告，遇到 Mod 打开失败或文本读取错误时抛出 `ModScanError`。传入 `on_error=errors.append` 时由调用方接收诊断。回调正常返回时，`MANIFEST` 阶段使用 dummy，`OPEN` 和 `TEXT` 阶段跳过该 Mod。回调主动抛错则终止。已有清单快照可用 `ModManager.from_inventory(inventory)`。所有计划互相独立。`manager.selection` 是只读基准。用 `manager.with_selection(plan.selection)` 复用同一声明图并在新基准上继续规划，名单必须按发现顺序完整覆盖该清单。

只关心加载过程时，将扫描顺序的已启用 Mod 传给 `berries.game.mods.dependencies.resolve_mod_loading()`，可分别查看首次资源扫描顺序 `mods`、成功注册的 `metadata` 和 `providers`、重名跳过的 `duplicates` 与仍被阻塞的 `issues`。详见 [Everest 依赖加载语义](everest-dep-loading.md)。

### 加载顺序和自定义策略

默认按[官方 Everest 规则](everest-dep-loading.md)静态推演，不检测或模拟 Everest Ultra。替换推演时，`LoadingStrategy` 接受按发现顺序排列的已启用 Mod 和关键字参数 `builtin_versions`，返回 `ModLoading`。使用输入中的对象，保留 `ModSnapshot` 携带的资源。每次推演的 `mods` 按资源顺序列出，`providers` 按注册顺序给出实际提供者。调整资源覆盖顺序可以直接复用 `load_everest()`，只替换结果的 `mods`。

```python
from dataclasses import replace

from berries import CampaignCatalog
from berries.game.dialog_sources import trace_dialog
from berries.game.mods.dependencies import load_everest, loading_strategy_context


def reverse_content(mods, *, builtin_versions):
    loaded = load_everest(mods, builtin_versions=builtin_versions)
    return replace(loaded, mods=tuple(reversed(loaded.mods)))


# 反转资源顺序以排查覆盖问题，模块注册结果保持不变。
with loading_strategy_context(reverse_content):
    catalog = CampaignCatalog.from_game_dir(game_dir)
    print(catalog.overrides)
    print(trace_dialog(game_dir, 'THEO_SISTER_NAME', lang='zh-cn').value)
```

`ModManager` 及其工厂、`CampaignCatalog.from_game_dir()`、`CampaignCatalog.from_installation()` 和 `trace_dialog()` 均接受 `loading_strategy=`。直接调用 `resolve_mod_loading()` 使用 `strategy=`。显式策略优先，否则按推演时的上下文选择。上下文退出后恢复先前策略，已返回的结果保持原样。自定义策略内部调用 `load_everest()` 可直接复用官方算法，避免递归调用自身。

扫描和黑白名单仍使用发现顺序。策略影响启停、增删、检查和求解中的加载验证，包括回溯与增量基准比较。实现应对相同输入给出稳定结果，保留必需依赖、版本和文件约束。策略不替换 SAT 编码、必需环排除和声明图的影响范围计算。

### 选择 Mod 接口

`berries.game.mods` 直接导出 `LocalMod`、`ModReader`、`ModScanner` 和 `ModManager`。其他类型按职责从相应模块导入。

| 模块（相对于 `berries.game.mods`） | 常用接口 |
|---|---|
| `manifest` | `parse_manifest`、`Manifest`、`ModuleMeta`、`ModuleSpec` |
| `inventory`、`scanner` | `ModInfo`、`Provider`、`ModInventory` 和 `ModSnapshot`、`ModScanReport` |
| `selection` | `ModSelection`、`ModChanges` |
| `lists` | `read_list`、`render_list`、`encode_list`、`update_list` |
| `dependencies` | `BuiltinVersions`、`DepGraph`、`DepDecl`、`Dependency`、`iter_deps`、`resolve_mod_loading`、`ModConflictRule`、`ModIssue`、`DepImpact` |
| `resolution` | `ResolutionConflict`、`ResolutionLimit`、`ModRequirement` |
| `management` | `ModView`、`ModCheck`、`ModPlan`、`ModResolvePlan`、`ModEnablePlan`、`ModDisablePlan`、`ModAddition`、`ModRemoval` |

查询清单和依赖声明时可以直接使用扫描结果，无需读取游戏程序集。`graph.duplicates` 按名称列出所有重名候选。

```python
from berries.game.mods import ModScanner, dependencies as deps

inventory = ModScanner(game_dir).scan_manifests()
graph = deps.DepGraph(inventory.mods)
for decl in graph.iter_dependents(['Helper']):
    print(decl.provider.filename)
```

### 用 Berries 构建管理页

[只读示例](../examples/inspect_mods.py) 展示模块详情、依赖缺口、启用预览和冲突策略。在仓库根目录运行 `uv run --package berries python examples/inspect_mods.py GAME_DIR A --conflicts-with B`。加 `--disable-other` 会预演关掉 B 并保留其余已启用文件。若保留的 C 仍需 B，示例会显示受阻原因。是否连带禁用 C 由调用方决定。示例不会写入名单或改动 Mod 文件。

```python
from berries.game.mods.dependencies import BlockedDep

view = manager.inspect()
for entry in view.providers('Example'):
    row = view[entry]
    print(row.filename, row.enabled, row.loaded)
    for dep in view.dependencies(entry):
        required, current = dep.spec.version, dep.current_version
        print(dep.name, required and required.text, current and current.text, dep.state)
    print(view.dependents(entry, scope='enabled'))
    for issue in row.issues:
        if isinstance(issue, BlockedDep):
            for cause in view.iter_root_causes(issue):
                print(cause.filename, cause.spec.name, cause.kind)
```

每次调用 `issues_for()`、`dependents()`、`roots()` 和 `conflicts()` 都会得到独立的列表，`gaps()`、`orphans()` 和 `orphan_reasons()` 返回按名称分组的字典，组内也是独立的列表。可以直接筛选、排序或删除条目。共享索引 `providers()`、`dependencies()` 和缓存的 `missing`、`duplicates` 保持只读。

- `view.issues_for(entry, recursive=True)` 返回该条目及下游的全部相关问题。只追溯其中一条依赖时，`view.iter_root_causes(issue)` 按声明去重，多条路径共享的根因只返回一次，同一清单中重复书写的声明分别保留。
- 需要显示传播路径时使用 `view.iter_dep_chains(issue)`。例如 A 依赖 B，B 缺少 C，得到的 `DepChain.path` 依次包含 A、B 的清单条目，`cause` 是 B 对 C 的 `MissingDep`。路径按需生成，多层分支可能产生大量路径。
- `view.modules` 按发现顺序列出所有清单条目。文件开关对应 `row.enabled`，条目是否注册对应 `row.loaded`，两者可能不同。`view.duplicates` 包含所有重名候选，即使它们没有同时启用。空数组清单没有模块行，Mod 仍在 `manager.mods`。
- `view.dependencies(provider)` 给出该条目的直接依赖，包括可选项与引擎。视图先解释引擎别名，再合并等价要求。每个 `DepStatus` 同时保留原声明、有效名称、候选、兼容候选、实际提供者和版本。状态包括 `satisfied`、`assumed`（没有提供引擎版本）、`missing`、`disabled`、`version`、`blocked`。可选项的缺失可供展示，不会因此新增加载错误。
- `view.dependents(provider)` 反查可使用该候选的声明，默认只含必需项。同一声明方仍可能有多种版本要求，计算独立引用者数量可按 `source` 去重。`scope` 可以为 `installed`、`enabled` 或 `loaded`。前两者限定声明方，最后一种要求引用双方实际注册且提供者绑定一致。`view.roots(scope=...)` 查该范围内没有必需引用者的条目，封闭环可能没有顶层条目。
- `view.missing` 只含物理缺失的必需项。`view.gaps()` 还包含已安装但均不兼容的要求。它们都保留每个来源的版本，不能把多个版本要求简单合并为最大值。
- `view.orphans(['Example.zip'])` 按指定移除文件预演，给出可能孤立的文件及其原来被引用的原因。默认考虑全部已安装的 Mod，传入 `enable_only=True` 时只考虑已启用的 Mod 及其引用。未提供移除目标时不会凭名称推荐删除。
- 已经有禁用或移除计划时，用 `plan.impact.orphan_consumers` 查看每个孤立候选原先被哪些文件引用。需要具体的声明和版本时，在操作前的视图调用 `view.orphan_reasons(plan.impact)`。两者都沿用计划的分析范围，包括连带禁用的依赖者，无需再次指定目标。
- 查看计划执行后的状态用 `plan.inspect()`。在同一份库存上以新选择继续规划时用 `manager.with_selection(plan.selection)`。复用同一份视图查询详情无需重新扫描、加载或求解。文件变化后应更新清单。预设持久化、弹窗、下载、安装、替换和卸载均由下游负责。

### 组合目标和冲突策略

```python
from berries.game.mods.dependencies import ModConflictRule
from berries.game.mods.manifest import ModuleSpec
from berries.game.version import Version

helper = ModuleSpec(name='Helper', version=Version(1, 2))
rule = ModConflictRule('Example', helper, 'Other')
if view.conflicts([rule]):
    print('这三个模块不宜同时启用')
plan = manager.resolve(
    ['Example', helper],
    keep_enabled='Tool.zip',
    keep_disabled='Old.zip',
    conflicts=[rule],
)
```

`ModConflictRule` 接收至少两个不同的模块名或 `ModuleSpec`，所有条件同时满足才命中。每个条件只需一个已启用的提供者满足，同一 Mod 里的多个模块也可以命中同一条规则。已有成员序列时可用 `ModConflictRule(*members)`。`rule.members` 是去重后的 `frozenset`，规则判等和哈希与成员顺序无关。

`enable()`、`disable()`、`remove()`、`disable_impact()`、`removal_impact()` 和求解参数 `keep_enabled`、`keep_disabled` 只接收文件名字符串或其可迭代对象，可直接传入 `manager.selection.enabled`、`manager.selection.disabled` 或 `mod.filename`。扫描和 `add()` 访问磁盘时使用宿主 `Path`。

只知道模块名时可通过 `manager.graph.providers('Helper')` 查看所有候选的 `filename` 和 `metadata.version`，自行决定操作哪些 Mod。例如下面的代码预览禁用全部提供 Helper 的 Mod。每个 Mod 中的其他模块也会一起禁用。

```python
providers = manager.graph.providers('Helper')
plan = manager.disable(p.filename for p in providers)
print(plan.changes.to_disable)
```

`ModuleSpec` 保存模块名和可选版本。`ModuleMeta` 保存完整的清单条目。`DepDecl.spec` 保留原始声明。`iter_deps(metadata)` 按 Everest 的别名规则生成 `Dependency`，其中 `spec.name` 是清单原名，`name` 是实际查询名称。

`resolve()` 的 `targets` 接受单个模块名、`ModuleSpec` 或两者组成的可迭代对象。只指定文件时可省略 `targets`，例如 `manager.resolve(keep_enabled='Example.zip')`。同时指定模块和文件时，先展开 `targets`，再展开 `keep_enabled`。在有多组可行版本时，这个顺序可能影响选版。

求解目标和冲突规则中的 `ModuleSpec` 沿用 Everest 兼容语义。省略依赖版本时默认要求兼容 `1.0`，直接传模块名则不限制版本。未装模块名可以作为 `ModuleSpec` 传入求解以获得结构化缺失诊断，普通字符串仍会校验是否为已知目标。

`view.conflicts()` 返回命中的原始规则对象，不改变计划，也不会让检查失败。把规则传给 `resolve()` 才会约束结果。预览后的规则可用 `rule.matches(manager.graph, plan.selection.enabled_set)` 检查。调用方自行管理冲突原因、提示文案和处理策略。

`resolve()` 默认从空集合求解。`incremental=True` 会固定当前启用的 Mod，未请求的旧 Mod 不会因此自动补齐依赖。`keep_enabled` 固定指定文件并展开依赖，`keep_disabled` 排除指定文件。两者都不会扩展到同名模块的其他候选 Mod。组合多次预览时检查每一步的求解状态和最终目标是否仍满足，按 `final.selection.changes_from(manager.selection)` 计算总差量。

## 读取游戏安装信息

```python
from berries import CampaignCatalog, GameInstallation

game = GameInstallation(game_dir)
print(game.game_dir, game.version)
if loader := game.mod_loader:
    print(loader.version, loader.data_dir, loader.mods_dir)
    report = loader.scan_mods()
    catalog = CampaignCatalog.from_installation(game, scan_report=report)
```

`game.version` 为 `None` 表示没有检测到游戏程序集，`game.mod_loader` 为 `None` 表示没有检测到加载器。检测到组件但无法提取版本时，`game.version` 或 `loader.version` 返回 `berries.game.version.DUMMY_VERSION`（`0.0.0-dummy`）。首次访问 `game.assembly_info`、版本、加载器或用该实例加载目录时读取程序集，检测结果（包括 `None`）在实例内复用。程序集读取或格式错误会抛出异常。更换游戏或加载器后重新构造实例。

只需要程序集信息时，使用 `berries.game.assemblies.AssemblyInfo.from_game_dir(game_dir)`。没有游戏程序集时返回 `None`。检测到游戏时返回 `AssemblyInfo`，其中 `game_version` 始终是 `Version`。`has_mod_loader` 表示是否检测到加载器。加载器版本未知时它仍为真，未检测到加载器时 `mod_loader_version` 为 `None`。`AssemblyInfo` 按对象身份判等，比较两次检测结果时请直接比较关注的字段。

只关心依赖检查时，使用 `berries.game.mods.dependencies.BuiltinVersions.from_game_dir(game_dir)`。已有安装对象时，使用 `BuiltinVersions.from_assembly(game.assembly_info)` 复用检测结果。两个入口都将未检测到的组件和占位版本转换为 `None`，保留真实开发版 `0.0.0-dev`。`BuiltinVersions.game` 和 `BuiltinVersions.mod_loader` 分别表示检查时采用的游戏版本和加载器版本，`None` 表示假定兼容。

默认数据目录为游戏目录，游戏目录有 `EverestXDGFlag` 文件时改用当前用户本地数据目录下的 `Everest`。扫描、名单读写和目录组装都使用该数据目录下的 `Mods`。

只传路径时，`CampaignCatalog.from_game_dir(game_dir)` 每次重新检测安装状态。已有安装对象时，`CampaignCatalog.from_installation(game)` 复用检测结果。两个入口都可通过 `scan_report` 复用同一 Mods 目录的内容扫描。确认游戏为原版时，两个入口都会忽略残留的 Mod。只有内容文件、没有游戏程序集时，仍可离线加载目录。`ModScanner(game_dir).scan()` 始终按文件扫描，独立于加载器是否安装。`ModManager.from_game_dir()` 自动读取可用版本，传入的 `BuiltinVersions` 只覆盖显式指定的版本。直接使用 `ModManager.from_inventory()` 时不读取程序集。

## 查找和读取一张地图

先用 `examples/list_maps.py GAME_DIR` 列出最终 SID 和 side，再指定目标：

```sh
uv run --package berries python examples/inspect_map.py "D:/Games/Celeste" "Celeste/1-ForsakenCity" --side A
```

核心组合如下；其中 `level` 来自 `catalog.campaigns` 中某个 Campaign 的 `levels`：

```python
from berries import CampaignCatalog, LevelSide, classify_map_entities
from berries.entities.config import load_default_entity_rules
from berries.game.map_data import load_map_data

catalog = CampaignCatalog.from_game_dir(game_dir)
map_file = level[LevelSide.A]
data = load_map_data(map_file)
rules = load_default_entity_rules()
for entity in classify_map_entities(data, rule_set=rules):
    print(entity.room, entity.name, entity.entity_id, entity.kind)
```

`Map` 表示绑定读取来源的具体 `.bin` 文件。`VanillaMap` 从原版 Content 读取，`ModMap.mod` 始终是 Mod `LocalMod`。在 `with mod.open() as reader` 中遍历 `reader.iter_maps()` 可枚举该 Mod 的地图。已有扫描快照时可用 `ModMap(file_path, snapshot.mod)` 绑定 `snapshot.map_files` 中的文件。`Level` 将一至三个 Map 组装为 A/B/C 面并提供最终 SID；`Campaign` 将 Level 按地图集组织。只有读取所选地图时才解析其二进制内容。

需要清单、Collab ID 或扫描时读取的语言时，使用 `snapshot = catalog.mod_for(map_file)`。查询按 Mod 路径在当前目录的 `catalog.loaded_mods` 中查找，包含被覆盖地图的来源。原版地图或该目录未加载的 Mod 返回 `None`。即使文件路径相同，不同目录快照也可以返回不同的扫描结果。`snapshot.dialogs` 保留扫描的语言范围，`map_file.mod.dialog_catalog()` 则按需访问 Mod。

文件路径推导的 `local_` 身份只是候选，不应替代 Level 的最终 SID。原版 SID 有 `Celeste/` 前缀，孤立的 `-B` 文件也不一定代表另一关卡的 B 面。分类输出只包含规则明确匹配的实体；没有输出不等于地图没有收集品，也不等于未知实体已获确认。

需要检查规则覆盖而不是只统计已分类实体时，使用全图解释入口：

```python
from berries.entities.classification import explain_map_entities

for item in explain_map_entities(data, rule_set=rules):
    print(item.room, item.element.name, item.status, item.rule)
```

`matched` 表示命中非空类别，`excluded` 表示规则明确排除，`unmatched` 表示没有命中规则。解释遍历所有房间的 entities，包含没有编辑器 ID 的实体；不将 triggers 当作实体。结果借用原始 MapElement 与规则对象，不复制内部属性；地图文件身份由调用方持有，房间与元素可定位该文件中的来源。

`MapElement.attrs` 和 `ClassifiedEntity.attrs` 通过 `Mapping` 查询。构造这些数据类可以传入普通字典。需要修改属性做自己的分析时，可用 `dict(entity.attrs)` 取得可编辑副本。

`ClassifiedEntity.room` 和 `key` 保留地图原名。核对存档时，使用 `berries.entities.classification.check_collected_entity_rules(data, collected, rule_set=rules, everest_room_tags=not isinstance(map_file, VanillaMap))`，其中 `VanillaMap` 来自 `berries.game.maps`，`collected` 是存档中的 `frozenset[MapEntityID]`。结果的 `collected_id` 保留存档身份，`raw_room` 指向匹配实体所在的原始房间，找不到实体时为 `None`。直接传入已解码地图时默认按 Mod 解释房间标签。详见[房间原名与运行时房间名](path-identity-semantics.md#房间原名与运行时房间名)。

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

读取时按 BIN 中的原始房名比较，重复时默认保留第一条。`MapData.from_bin()`／`read()`、`BinMapFile.open()` 和地图加载函数都接受 `on_conflict(old, new)`。每次冲突依文件顺序传入当前保留的节点和新节点，回调须返回同名的 `level` 元素，结果保留第一条的编排位置。`BinMapFile` 在首次建立房间索引时调用冲突回调，仅解码参与合并的房间。写出会移除已消歧的条目，显式新增或改名造成的重名会报错。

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

## 查询 Dialog 覆盖来源

`trace_dialog()` 查询单个语言的键，忽略键名大小写，不回退到其他语言。`trace.value` 是合并所有生效来源后展开引用、清理显示命令的文本。缺失为 `None`，显式留空为 `""`。每条定义记录物理来源、原始键名、起始行号和未经展开的值。原版的 `order` 为 0，后续 Mod 从 1 开始按 `ModLoading.mods` 编号。同一文件内的重复定义也按行保留。

| `state` | 含义 |
| --- | --- |
| `overridden` | 参与加载，随后被同名定义覆盖，即使文本相同。 |
| `effective` | 参与加载的最后一条定义。 |
| `unloaded` | Mod 已启用但资源未加载。 |
| `disabled` | Mod 已禁用，仅在指定 `include_disabled=True` 时读取。 |

后两类没有加载序号，不参与覆盖和引用展开。查询只追踪直接定义该键的文本文件。若原始值含 `{+OTHER}`，可再查 `OTHER` 的来源。实际运行中由代码动态修改的文本和二进制语言导出不在静态推演范围内。

```python
from berries.game.dialog_sources import trace_dialog

trace = trace_dialog(game_dir, 'THEO_SISTER_NAME', lang='zh-cn', include_disabled=True)
for entry in trace.definitions:
    print(entry.state, entry.path, entry.line, repr(entry.raw))
print(repr(trace.value))
```

可传入 `selection=plan.selection` 预览本地已安装 Mod 的其他启用范围，不写入名单。查询只读取指定语言，每个 Mod 打开一次。只分析给定文本时，`dialog.iter_definitions(text)` 依次返回从 1 开始的行号、键名和原始值。

## 编辑 Dialog 原文

`berries.game.dialog.compose()` 接受字符串或文本流，返回可直接编辑的 `Document`。文本流从当前位置读取，由调用方关闭。第一条赋值之前如有游离正文，`header` 保留从文件开头到最后一行游离正文的内容，正文解析为 `ValueLine`。其后紧邻第一条赋值的注释和空行归入该条目的 `leading_lines`。没有赋值时，所有行都归入 `header`。`rename()` 和 `rename_many()` 跳过 `header`，游戏也会忽略这些游离正文。

`body` 保留定义顺序、重复键及原拼写。条目之间的注释和空行归接下来的 `Entry`，正文内部的注释和空行随该条目移动，末尾的注释和空行留在 `footer`。`language`、`font` 等设置使用同一种节点，在数据读取和语义改名时按特殊键处理。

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

`serialize()` 保留节点中的空白、注释、控制命令拼法和末尾空行，统一用 LF 拼接。编码和 BOM 交给文件 I/O。花括号命令使用 `Command`，方括号头像语法使用 `PortraitDisplay`，例如 `dialog.PortraitDisplay('madeline ', dialog.ref('FACE'))`。两种节点都可以包含引用。`rename()` 和 `rename_many()` 支持原地修改 `Document` 或 `Dialog` 的定义与引用。`rename_many()` 的替换表接收 `collex.CaseFoldMapping[str]`，全部按修改前的名称匹配，目标键冲突时按数据映射的原迭代顺序以后者为准。直接改 `entry.key` 只改定义。

只提取数据时使用 `loads()` 或 `load()`，它们和 `load_dir()` 都接受 `mode`。`'raw'` 保留值行空白、续行缩进及空首行。`'normalized'` 处理空白、头像简写、转义和隐式换页。`'resolved'` 再展开引用，缺失引用和循环回边使用 `[XXX]`。默认的 `'cleaned'` 最后清除控制命令，`{n}` 输出 LF，`{break}` 输出 FF。若需要与 Everest 的 `Language.Cleaned` 一样把两者都表示为 LF，可在 `'resolved'` 后显式传 `newpage='\n'`。键匹配沿用 `casefold()`，部分 Unicode 键与 .NET `OrdinalIgnoreCase` 有差异。

多目录读取先合并原始或规范化后的定义，再展开引用。这样引用可以找到其他来源的定义，并使用最终覆盖值。`normalize()`、`resolve()` 和 `clean()` 各自处理一个字符串，对应的 `_all` 函数原地处理一个语言映射。

从 SID、地图文件或地图集目录派生查询键时使用 `berries.game.dialog_keys`。例如，`dialog_keys.map_file_key(ContentPath('Maps/Author/Pack/A.bin'))` 得到 `Author_Pack_A`。查询已组装的章节和地图集时直接使用 `Level.dialog_key` 和 `Campaign.dialog_keys`。

检查文件中的定义键时用 `dialog.is_identifier(key)`，默认与 `dialog.loads()` 和 `dialog.compose()` 共用规则，允许中文等 Unicode 字符，要求键非空。显式传入 `ascii=True` 时采用 Everest 诊断缺失翻译时的 `Dialog.IsValidId` 规则，仅允许 ASCII 字母、数字和下划线，也接受空串。查询翻译时应先查找实际定义，避免提前过滤已定义的 Unicode 键。

`serialize()` 检查每个条目的定义键，`dump()` 和 `dumps()` 检查应用 `key` 转换后的输出键。无效键会引发 `ValueError`，`dump()` 在校验通过后才写入流。`rename()` 和 `rename_many()` 只对实际改名的定义检查新键，校验失败时保留原有定义和引用。仅匹配引用的替换仍按引用语法处理。

`dialog.load_dir()` 接受任意名称且满足 `berries.filesystem.ReadablePath` 协议的目录。按游戏规则查找拼写精确的 `Dialog` 目录时，使用 `content.iter_dialog_files(root)`。协议只需要 `name`、`exists()`、`is_dir()`、`is_file()`、`iterdir()` 和 `read_bytes()`，无需继承基类。自定义后端用 `OSError` 表示访问失败。读取失败默认抛出 `DialogReadError`。传入 `on_error` 时，回调返回后继续读取其他语言，回调自身的异常直接传播。

`DialogReadError.path` 指向出错的目录或文件，`cause` 保留原始异常。原生目录使用宿主平台的纯路径，具名 ZIP 使用 `CompositePath`，例如 `Example.zip!/Dialog/English.txt`。匿名 ZIP 保留完整的归档内路径。自定义目录只提供自身名称时，错误位置形如 `Dialog/English.txt`。若需要标识多个内存来源，调用方可在回调中补充来源名称。

`load_files()` 按传入顺序读取文件，只要求 `fs.ReadableFile` 的 `name` 和 `read_bytes()`。`load_files()`、`load_dir()` 和 `dialog.merge()` 都返回可编辑的 `dict[str, Dialog]`。扫描报告的 `ModSnapshot.dialogs` 使用 `frozendict[str, FrozenDialog]` 保存各语言的原始定义快照。

读取接口收到未知的 `mode` 时会在读取前抛出 `ValueError`。`resolve(value, env)` 只查询传入的 `collex.CaseFoldMapping[str]`，`resolve_all(data)` 则原地更新可编辑的 `Dialog`。引用解析沿用 `[XXX]` 截断循环。循环的展开结果可能随起点和遍历顺序变化，单字符串的 `resolve()` 与逐键的 `resolve_all()` 可能得到不同结果。

只写定义映射时用 `dumps(data)` 或 `dump(data, stream)`。默认保留值文本且不额外追加末尾换行。`separators` 与 `json.dumps()` 的同名参数顺序一致，依次指定定义之间、键和值之间的分隔符，例如 `separators=('\n\n', '= ')`。显式指定分隔符时会去掉值首行的前导空白。还可指定续行缩进、输出键拼写和排序。要在 Raw 或 Normalized 数据中统一头像的书写形式，可指定 `portrait='display'` 或 `portrait='command'`。可能改变语义的转换保留原拼法。

```python
from berries.game import dialog

merged = dialog.merge(dialog.load_dir(directory, mode='normalized') for directory in directories)
for entries in merged.values():
    dialog.resolve_all(entries)
    dialog.clean_all(entries)
```

### 按需访问本地 Mod 与原版 Dialog

`LocalMod(path)` 接受目录或 ZIP 路径，构造时不扫描安装目录。`mod.open()` 立即检查路径、打开 Mod 并返回 `ModReader`，打开失败时直接抛出异常。使用 `with mod.open() as reader` 可在退出时自动关闭 ZIP。单独调用 `reader = mod.open()` 时，请在 `finally` 中调用 `reader.close()`。

同一会话内的多次读取共用一个目录或 ZIP。文件路径操作通过 `reader.root` 进行。请在关闭前消费文件迭代器。已经读出的清单、合集标识、原始定义和地图对象可以继续使用，`ModMap.open()` 会重新打开来源。

```python
from berries import LocalMod

mod = LocalMod('Example.zip')
with mod.open() as reader:
    manifest = reader.read_manifest()
    collab_id = reader.read_collab_id()
    maps = list(reader.iter_maps())
    definitions = reader.read_dialogs(languages={'zh-cn', 'en'})
```

`read_manifest()` 对缺失或空文件返回 `None`，对 YAML 空数组 `[]` 返回空元组。`iter_maps()` 按发现顺序产生地图，无需预先读取清单、Dialog 或地图布局。只需相对路径时可用 `iter_map_files()`。`read_dialogs()` 立即读取所选语言的原始定义，保留跨来源引用。

已有清单文本时直接调用 `berries.game.mods.manifest.parse_manifest(text)`，无需提供 Mod 路径。`ModReader.read_manifest()` 遇到解码或解析错误时，用 `add_note()` 在原异常上附加实际文件位置，包括 ZIP 内的成员名。批量扫描时，`ModScanError.mod_path` 指向 Mod 的 ZIP 文件或目录，`relpath` 是相对于 Mod 根目录的路径。打开 Mod 失败时，`relpath` 为空字符串。

清单中的版本在 Python 中使用 `berries.game.version.Version`。构造时可传入两到四个整数或字符串。传入已有版本时，`Version(version)` 直接返回原对象。`repr(version)` 保留构造形式，例如 `Version(1, 4, 0, 0)` 和 `Version('1.4.0.0')`。

版本判等、哈希和 `str(version)` 都只看数值分量。例如 `Version('01.02-preview')` 和 `Version(1, 2)` 相等，转成字符串均为 `'1.2'`。只读属性 `version.text` 保留原文，这两个版本分别返回 `'01.02-preview'` 和 `'1.2'`。清单序列化使用 `version.text`。检查依赖兼容性使用 `is_compatible_with()`。

`version.as_tuple()` 按顺序返回 `major`、`minor`、`build` 和 `revision` 四个整数，可直接用于数值排序。各分量也可通过同名只读属性访问，省略的 `build` 和 `revision` 为 `-1`。例如 `Version('1.2').as_tuple()` 返回 `(1, 2, -1, -1)`，小于 `Version('1.2.0').as_tuple()`。

自定义 Pydantic 模型需要相同的字符串格式时，字段使用 `berries.game.mods.manifest.ManifestVersion`。单独校验或序列化时使用 `TypeAdapter(ManifestVersion)`。

从 `berries.game.mods` 导入 `ModScanner`，扫描报告和诊断类型位于 `berries.game.mods.scanner`。读取单个目录或 ZIP 可直接用 `ModScanner().read_mod_info(path)` 或 `ModScanner().read_mod_snapshot(path)`。扫描整个安装目录时使用 `ModScanner(game_dir)`，其 `scan_manifests()` 读取包括禁用的 Mod 在内的清单，返回 `ModInventory`。单个 Mod 的清单结果 `ModInfo` 适用于已安装的 Mod 和待添加的本地 Mod。`manifest` 保存整个 Mod 的清单，每个条目对应一个 `ModuleMeta`。`is_archive` 记录扫描时的来源类型。

`mod.primary` 是清单首条 `ModuleMeta`，空清单时为 `None`。`ModSnapshot` 保证清单非空，可以直接读取 `snapshot.primary.name`。未声明版本时 `snapshot.primary.version` 为 `None`，有版本时用 `snapshot.primary.version.text` 取得原文。`mod.module_names` 按清单顺序返回全部模块名，保留重复项，空清单返回空列表。

扫描报告及其 JSON 中，`disabled_filenames` 保存禁用的 Mod 文件名或目录名，`disabled_module_names` 保存从这些 Mod 中读取到的模块名并去重。同名模块也可能由其他已启用的 Mod 提供。打开 Mod 失败时，`ModScanStage.OPEN` 对应的阶段值为 `open`。

按模块名查询 GameBanana 时，用 `await client.lookup(module_name=snapshot.primary.name)` 查询首个模块。镜像返回的 `files[].mods` 在 Python 中对应 `GameBananaFile.modules`，`submission.contains_module(name)` 只匹配镜像列出的模块名。镜像可能没有收录同一 Mod 的全部模块。

目录组装需要 `scan()` 返回的 `ModScanReport`，传入清单快照会抛出 `TypeError`。`ModScanner.read_mod_snapshot(path)` 成功时返回 `ModSnapshot`，`ModScanReport.mods` 中的每一项也是这个类型。`snapshot.manifest`、`collab_id`、`map_files` 和 `dialogs` 保留扫描当时读取的内容。`snapshot.mod` 是绑定到该路径的 `LocalMod`，可用 `snapshot.mod.open()` 重新打开 Mod。`snapshot.mod.dialog_catalog()` 独立按需加载，已有的扫描快照不会随文件变化而更新。报告 JSON 仍在每项顶层导出 `path` 和由路径派生的 `filename`，不包含资源对象及其缓存。

已有去除 BOM 且换行统一为 LF 的文本时，直接调用 `berries.game.mods.local.parse_collab_id(text)`。它会去除首尾空白，空白 ID 返回 `None`，多行 ID 保留全部行。两种情况默认记录警告，也可用 `on_warning` 接收 `empty` 或 `multiline`。

`ModReader.read_collab_id()` 读取 `CollabUtils2CollabID.txt` 时处理 UTF-8 BOM 和换行，文件缺失时静默返回 `None`。默认警告包含 Mod 路径和文件名，也可通过 `on_warning` 接收警告。`ModScanner` 可用 `on_collab_id_warning(path, issue, disabled)` 接收警告，未提供回调时也使用日志。两种警告都允许扫描继续，读取或解码失败仍由 `on_error` 处理。

```python
from pathlib import Path

from berries import GameInstallation, LocalMod, Localizer
from berries.game import dialog

game = GameInstallation(Path('Celeste'))
loader = game.mod_loader
if loader is None:
    raise RuntimeError('未检测到 Mod 加载器')
mod = LocalMod(loader.mods_dir / 'Example.zip')
catalog = dialog.Catalog.merge([game.vanilla.dialog_catalog(), mod.dialog_catalog()])
catalog.preload(['zh-cn', 'en'])
print(Localizer(catalog, 'zh-cn').get('TITLE'))
```

`dialog.DialogEntries` 表示单种语言的文本条目，按 Dialog key 查询。`dialog.DialogDefinitions` 按语言代码组织这些条目。`dialog.Catalog.from_raw()` 和 `dialog.merge()` 都能接收普通嵌套字典。已有原始定义时，可用 `catalog = dialog.Catalog.from_raw({'en': {'TITLE': 'Title'}})` 创建查询视图。

`berries.game.localizer.LocalizedDialogs` 表示供 `Localizer` 查询的多语言文本。查询顺序是 `dialogs[lang][key]`，语言代码精确匹配，内层 Dialog key 忽略大小写。例如，`catalog['en']['title']` 会找到上面的 `TITLE`。每种语言的文本可以是 `CaseFoldDict[str]`、`FrozenCaseFoldDict[str]` 或自定义的 `collex.CaseFoldMapping[str]` 子类实例。`Localizer` 借用传入的映射，能看到后续变化，不转换普通字典。要查看同一个键在各语言下的文本，可用 `Localizer(catalog).translations('TITLE')`，返回的 `Translations` 以语言代码为键。

`dialog.Catalog` 是按语言求值的只读映射。列出语言、检查成员和求长度只发现文件。首次查询 `catalog['en']` 会读取所有来源的英语定义，按传入顺序覆盖，再统一规范化、展开引用和清理命令，返回缓存的 `FrozenDialog`。缺少语言时下标查询抛出 `KeyError`。`preload(languages)` 忽略缺少的语言，同一来源的一批语言共用一次打开操作，省略参数时加载全部语言。

`Catalog.merge()` 组合来源时不读取文本。组合视图共享原始定义缓存，各自在自己的覆盖环境中求值。组合顺序由调用方指定，需要按完整依赖关系加载时使用 `CampaignCatalog.from_installation(game)`。扫描与原版读取仍按指定语言收集原始定义并报告错误，`CampaignCatalog.dialogs` 在已有快照上按语言求值，查询时不会重开游戏文件。

已有可重复读取的文件可直接传入 `dialog.Catalog(files)`。文件依赖打开的会话时，使用 `Catalog.from_opener(open_files)`，其中无参函数每次返回一个借出文件集合的上下文管理器。已有原始定义时使用 `Catalog.from_raw(data)`。直接读取本地来源时，文件错误在首次需要相应数据时报告。语言列表和成功读取的定义会缓存，源文件变更后再次调用 `dialog_catalog()` 创建新目录。要复用缓存，请持有之前返回的 `Catalog`。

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

Ender's Blender 的 `first_clear` 与 `last_saved` 为并列的普通字典，不把初见数据作为整个文件的默认查询。按 SID 和 side 查询时先通过 `room_key` 显式编码 Mod 的协议键，再调用字典接口；全量遍历保留原协议键，因为 `_B/_C` 后缀可能与 A-side SID 歧义。Collab 会话通过 `slot.mod(CollabUtils2Save).sessions` 按 SID 查询，首次读取 `entry.value` 时解析嵌套 XML，即使会话放错了键也能读取。按外层键使用会话前可调用 `entry.validate_sid(session)`。主动赋值和写出时要求 SID 匹配。`del entry.value` 放弃编辑，恢复按需解析原文。

自定义 `ModSave` 用 `ClassVar[str]` 声明 `module_name`，取清单中对应模块的 `Name`。可配合 `XmlFile`、`YamlFile` 和通用的 `TextDocIOMixin`，也可以直接实现接收路径的 `read()`。`slot.mod()` 和具体格式的 `read()` 都能检查必选参数、参数类型和关键字拼写，并推导出具体存档类型。

```python
from typing import ClassVar, Self

from berries.game.saves import SaveSlot
from berries.game.saves.files import ModSave
from berries.text_doc_io import TextDocIOMixin


class ExampleSave(TextDocIOMixin, ModSave):
    module_name: ClassVar[str] = 'Example'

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
from berries.game.localizer import Localizer

layout = MapLayout.from_bin_map(data, entity_rules=rules)
localizer = Localizer(catalog.dialogs)
title = localizer.level_name(level, fallback=True)
asyncio.run(MapPreview(map_file, layout, title=title, dialogs=catalog.dialogs).preview())
```

`Localizer` 对章节、地图集和合集提供同一套接口。`level_name()`、`campaign_name()`、`collab_name()` 默认在首选语言和英语均缺失时返回 `None`，传入 `fallback=True` 则返回游戏展示名。显式空翻译始终保留。`*_names()` 只列出实际翻译，`*_fallback()` 直接生成缺少翻译时的名称。

章节缺少翻译时显示 Everest 的 Dialog 标记。已组装章节按主地图或原版 `AREA` 键生成标记，单独的 Mod 地图文件可用 `default_map_name(map_file)`。地图集使用 LevelSet 回退，合集使用大厅对应的 LevelSet。两者都优先查询带 `levelset_` 前缀的键，每个键查完首选语言和英语后再尝试下一个键。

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

加载地图目录遇到清单格式错误时默认警告并以 dummy 身份加载资源。其他扫描错误和原版 Dialog 读取错误默认抛出异常。需要继续并保留部分结果时，可显式传入 `on_scan_error` 与 `on_error` 回调。

```python
scan_errors = []
dialog_errors = []
catalog = CampaignCatalog.from_installation(
    game, on_scan_error=scan_errors.append, on_error=dialog_errors.append
)
```

回调返回表示接受继续；回调抛出则中止。错误对象保留来源和原因，应用负责展示，不应丢弃列表后将部分结果描述为完整加载。`catalog.issues` 另行记录依赖、保留地图集身份和隐藏设置等已读取内容的领域问题，与读取错误不是同一来源。单图读取失败以 `ValueError` 报告，配置加载也可能失败；应在应用边界处理，避免把失败当成空地图。

`load_map_data()` 内部按上下文打开并关闭来源。需要文件流时使用 `with map_file.open() as file`，可直接调用 `file.read()` 或传给 `MapData.read(file)`。需要条目路径或 ZIP 元数据时，使用 `with map_file.open_root() as root` 打开来源，再用 `root / map_file.file_path` 定位条目。也可用 `with mod.open() as reader` 访问 `reader.root`，或用 `berries.game.content.open_root(path)` 打开任意内容目录或 ZIP。根与子路径共享外层上下文内打开的 ZIP。用 `with (root / file_path).open() as file` 打开成员流，退出内层上下文只关闭该流。

`berries.filesystem.FSPath` 是 `Path | ZipPath`。目录使用原生 `Path`，保留宿主写入能力。读取外部提供的游戏资源名时先用 `ContentPath(raw_name)` 校验，再拼接到根。虚拟路径和校验规则从 `berries.game.content` 导入。通过 `content.find_exact_child(root, 'Maps')` 按实际拼写查找直接子项；`content.iter_map_files(root)` 产出相对于内容根的地图路径，包含可见的子目录地图。`content.iter_dialog_files(root, languages=...)` 按来源顺序产出语言文件，可在内容根打开期间交给 `dialog.load_files()` 读取。Mod 文本需要保留原始换行并处理 UTF-8 BOM 时使用 `path.read_text(encoding='utf-8-sig', newline='')`。

通用 `berries.filesystem.open_fs()` 保留 ZIP 原始名称。需要 Everest 的成员选择规则时，`content.open_fs(path)` 立即打开文件系统，使用 `with` 或显式调用 `close()` 释放资源。只需根路径时可用 `with content.open_root(path) as root`。

原先使用 `ContentZipFile` 的代码可直接使用标准库的 `zipfile.ZipFile`。用 `content.open_zip_root(archive)` 借用已打开的归档，退出后由调用方关闭归档。原先的 `archive.member_index.entries` 和 `archive.member_index.invalid_paths` 分别改读 `root.fs.members` 和 `root.fs.invalid_paths`。同一归档的不同文件系统视图可使用各自的[成员选择规则](path-identity-semantics.md#zip-原始条目索引与忽略策略)。

```python
from zipfile import ZipFile

from berries.game import content

with ZipFile('Example.zip') as archive, content.open_zip_root(archive) as root:
    for path, info in root.fs.members.items():
        print(path, info.orig_filename)
    print(root.fs.invalid_paths)
```

ZIP 成员相对于同一视图的根得到 `PurePosixPath`，相对于宿主目录得到 `CompositePath`。例如，假设当前目录的 `Mods` 下有一个 `b.zip`，可以在归档关闭后还原成员的位置。

```python
from pathlib import Path, PurePosixPath

import berries.filesystem as fs

base = Path('Mods')
with fs.ZipFileSystem(base / 'b.zip') as archive:
    member = archive.root / 'file.bin'
    assert member.relative_to(archive.root) == PurePosixPath('file.bin')
    relative = member.relative_to(base)
    location = member.as_composite()

assert str(relative) == 'b.zip!/file.bin'
assert base / relative == location
```

`CompositePath` 只做路径运算。可以把一个组合路径作为下一个容器的 `outer` 来表示嵌套位置。每层保留自己的大小写和分隔符规则，边界由构造时指定，扩展名不参与判断。展示用的 `!/` 不能用于解析路径。读取内容仍需使用打开的文件系统，组合路径不能直接传给 `open()`。

`GameInstallation` 和 `VanillaContent` 是按实例区分的资源访问入口，比较位置时分别使用 `game.game_dir` 和 `game.vanilla.path`。同一安装对象复用 `game.vanilla`，每次调用 `game.vanilla.dialog_catalog()` 得到独立的缓存。`CampaignCatalog.from_installation(game)` 每次返回新目录，已加载的目录不会自动跟踪文件变化。

目录与 ZIP 的内容条目都支持 `entry.open(mode='r', buffering=-1, encoding=None, errors=None, newline=None)`。默认打开文本流，`'rb'` 打开二进制流。ZIP 已自行缓冲解压，显式指定大于 1 的 `buffering` 会在其上加一层读取缓冲。
