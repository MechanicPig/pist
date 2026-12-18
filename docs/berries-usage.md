# Berries 使用指南

以下示例在仓库中通过 `uv run --package berries python ...` 执行，不依赖 Pist 的记录数据库、表格配置或 UI。入口参数使用 `pathlib.Path`；游戏目录指包含 `Content/` 的 Celeste 安装目录，而不是 `Mods/`。

## 接口层次

根包导出是常用入口的集合，不是所有可复用能力的清单；子模块按以下边界使用：

| 层次 | 接口与职责 |
| --- | --- |
| 公共读取与解释 | GameInstallation、LocalMod、VanillaContent、CampaignCatalog、Map/Level/Campaign、Localizer、存档 Reader、规则模型与分类、MapLayout、MapPreview。GameBananaClient 只承诺经 WEGFan 按 Mod 元数据名查询，不是完整 GameBanana API。 |
| 公开底层事实 | MapData/MapElement、FileSystemPath/ContentPath、精确规则和结构化诊断。支持自定义检查器；调用方须遵守身份、可变性和资源所有权约定。Enders 原始映射保留协议键，不保证可无歧义地还原 SID 与 side。 |
| 高级预览扩展 | PreviewNavigation 的页面历史与目标加载、PreviewAssets 的资源选择、PreviewSession 的短期 loopback 会话可供应用组合。 |
| 内部传输与实现 | 预览 HTTP 路由、JSON 字段及请求响应模型（包括 OpenMapReq、EntranceResp 和 entrances() 的序列化适配）、WEGFan 搜索 envelope、ZIP 私有索引缓存、下划线符号。不因可以导入而承诺兼容；前后端或仓库内消费者须同步调整。 |

高级预览扩展仍使用随包提供的浏览器模块与会话机制，不是任意第三方前端的稳定 REST 协议。当前 MapPreview.preview() 会打开浏览器并等待退出；PreviewSession.run() 同样拥有服务和浏览器的生命周期，close() 请求结束等待，run() 退出时释放服务。当前没有独立的 start/URL/close 嵌入契约，不建议应用访问私有 runner 或 socket 来模拟该接口。

向用户显示异常时可用 `berries.utils.format_error(error)`，按顺序输出当前异常的正文和 `add_note()` 附加的备注，省略异常类型、调用栈和异常链。若已整理好展示文案，使用 `format_error(error, message=summary)` 保留备注并替换正文。

## 管理本地 Mod

在仓库内运行 `uv run --package berries berries mods --help`。已安装 Berries 时直接用 `berries mods`。以下命令假设游戏目录是 `D:/Games/Celeste`，目标可以是精确的模块名、ZIP 文件名或目录名。多个目标用空格分隔。遇到歧义可用 `file:Example.zip` 或 `name:Example` 指定身份，名称区分大小写。

```sh
berries mods list D:/Games/Celeste
berries mods check D:/Games/Celeste
berries mods check D:/Games/Celeste --skip-unreadable
berries mods gaps D:/Games/Celeste
berries mods gaps D:/Games/Celeste --scope enabled --include-optional
berries mods check D:/Games/Celeste --conflict A B
berries mods dependencies D:/Games/Celeste Example -r
berries mods dependents D:/Games/Celeste Helper -r --include-optional
berries mods enable D:/Games/Celeste Example -r
berries mods enable D:/Games/Celeste Example -r --include-optional
berries mods enable D:/Games/Celeste Example -r --apply
berries mods disable D:/Games/Celeste Example -r
berries mods disable D:/Games/Celeste Helper --dependents
berries mods add D:/Games/Celeste D:/Downloads/NewMap.zip
berries mods remove D:/Games/Celeste Example
berries mods resolve D:/Games/Celeste Example Other --blacklist off.txt --whitelist on.txt
berries mods resolve D:/Games/Celeste Example --keep-enabled Tool --keep-disabled file:Old.zip --conflict A B
berries mods check D:/Games/Celeste --blacklist off.txt --whitelist on.txt
```

所有命令都会读取已安装包的清单，包括禁用包。缺少清单或文件为空时使用 dummy 元数据。合法的 `[]` 只保留物理包，可用 `file:` 指定，既不注册模块也不加载资源。清单格式错误时也使用 dummy，并报告警告。例如 `Example.zip` 的版本只写了 `1` 时，整包仅提供 `_zip_Example`，版本为 `0.0.0-dummy`，原有模块名和依赖声明均不生效。目录包使用 `_dir_目录名`。可按物理包名启停，磁盘上的清单保持原样。

无法打开包、读取或解码清单时，命令默认中断并返回 2，不会写入名单。`--skip-unreadable` 允许逐包警告并跳过此类错误，格式错误的包仍保留 dummy 身份。`add` 对待添加的包使用相同规则。跳过后可能遗漏依赖者，也可能把仍有用途的依赖判为孤立。使用递归禁用或采纳移除建议前请核对警告。`--allow-issues` 只适用于静态加载问题，不能跳过扫描错误或求解失败。

- `list` 显示物理包、启用状态和全部模块版本。`check` 区分缺失、禁用、版本不兼容、候选阻塞、必需依赖循环和重名，列出声明方与候选包。检查、启停、增删预览与求解时均可传 `--everest-version 1.6000.0 --celeste-version 1.4.0.0`，未传的引擎版本假设兼容。静态分析不运行 DLL。
- `gaps` 按模块名汇总未安装或没有兼容版本的本地依赖，列出各个声明者、版本要求和不兼容的候选文件。默认包含禁用包的必需声明，`--scope enabled` 只检查启用包的声明，`--include-optional` 额外检查可选项。有兼容文件但未启用属于开关问题，用 `check` 诊断。
- `dependencies` 列出目标声明的依赖，`dependents` 反查哪些模块声明了对目标的依赖，即使目标尚未安装也能按名称反查。两者都包括禁用包，默认只列直接必需依赖，加 `-r` 递归展开，加 `--include-optional` 包含可选依赖。`name:Example` 选择所有同名模块，`file:Example.zip` 选择整个包中的模块。查询保留原始声明和版本，判断实际加载情况请用 `check`。
- `enable` 和 `disable` 默认只处理目标包。`-r` 启用时递归补齐必需依赖，保留已启用的包；禁用时一并禁用其他启用包不再需要的必需依赖。`disable --dependents` 同时处理失去必需依赖的上游包，可与 `-r` 组合。默认不自动启停可选依赖。给 `enable -r` 或 `resolve` 加 `--include-optional` 会递归要求已安装且版本兼容的可选项。没有安装的可选项仍可缺省，已加载却不兼容的可选项仍会阻塞加载。
- 两个启停命令默认预览，加 `--apply` 才更新游戏的 `Mods/blacklist.txt`，按写入时读取的黑名单应用计划中的开关变化，保留注释、无关条目、UTF-8 BOM 和原有换行。CLI 直接写回文件，不检测并发修改，也不提供写入中断保护。仅剩加载问题时可加 `--allow-issues --apply` 写入并保留诊断。出现 `[conflict]` 或 `[limit]` 时，名单只用于诊断，不能写入或导出。不会改动 CeleMod 的配置档。
- `add` 读取待添加的本地 ZIP 或目录，按当前文件名预演启用，报告要补齐的包和版本。`remove` 预演移除，列出受影响的包及可能一并移除的必需依赖，同时保护禁用包的依赖。没有安装历史，候选也可能是用户主动安装的独立 Mod。两条命令均不下载、复制或删除包。
- `resolve` 从空选择开始，按目标生成独立方案。默认打印完整名单，指定路径时只新建相应文件，已有文件不覆盖。有加载问题时只报告问题。黑名单列出所选范围以外的物理包，白名单列出全部选中包。Everest 默认让白名单覆盖黑名单中的对应条目，其余包仍按黑名单判断。要临时复现结果，可同时使用 Everest 的 `--blacklist` 和 `--whitelist`，或开启 `WhitelistFullOverride` 后仅用白名单。Berries 的 `check` 可用 `--whitelist-full-override` 模拟后者。CLI 名单路径相对于当前工作目录，传给 Everest 时可使用绝对路径。
- `resolve` 支持重复指定 `--keep-enabled` 和 `--keep-disabled`。禁止一个模块名会排除它的所有提供文件，只排除某个版本请明确给出 `file:`。用 `--conflict A B` 声明一对不宜同时启用的模块或 `file:` 文件，可重复。对于 `check`，命中仅显示警告；对于 `resolve`，命中会触发改选，没有其他解时禁止导出。

`resolve`、`enable -r` 和 `add` 都可以用 `--max-cycle-rounds N` 指定本次求解的轮数上限。`N` 必须是正整数，默认取 32 与本次参与分析的物理包总数中的较大值。首次选择算一轮，发现必需依赖环或加载推演失败后，每排除一个候选组合并重新选择再算一轮。若最后一轮仍需回溯，命令报告 `[limit]`，返回 1 且不写入名单。此时仍可能有解，可调高上限再试。

命令成功返回 0，`gaps` 找到缺口、求解失败或存在静态加载问题返回 1，参数、目标或文件操作失败返回 2。预览和实际写入分别基于当次扫描。`resolve --skip-unreadable` 导出黑名单时会附上跳过的文件名，因为这些包仍在磁盘上。启停命令只更新计划涉及的开关，不改动跳过的包。`add` 仍将这些文件名视为已占用。传入 `.` 时使用当前目录名检查重名。

写入的名单若以文件名中的 U+FEFF 开头，会额外写入 UTF-8 BOM，确保读取时保留文件名首字符。移除黑名单首行后也会重新检查。

```python
from pathlib import Path

from berries.game.everest import Version
from berries.game.mods import ModManager

manager = ModManager.from_game_dir(
    Path('D:/Games/Celeste'), builtin_versions={'Everest': Version.parse('1.6000.0')}
)
for item in manager.iter_dependents('Helper', recursive=True):
    print(item.mod.filename, item.metadata.name, item.dep.name)
print(manager.removal_impact('Example').orphaned)
plan = manager.resolve(['Example'])
print(plan.resolution_issues, plan.issues)
if plan.can_apply():
    print(plan.selection.enabled, plan.selection.disabled)
print(manager.disable(['Example'], recursive=True).changes.to_disable)
```

| 入口 | 结果 | 主要用途 |
| --- | --- | --- |
| `manager.selection` | `ModSelection` | 快照的启用与禁用文件名，读取时无需推演加载。 |
| `inspect()` | `ModView` | 一次加载检查，复用模块行、清单条目、候选、依赖状态和反向引用索引。 |
| `check()` | `ModCheck` | `selection` 对应受检范围，`loading` 保存本次静态加载结果，`issues` 结合安装清单解释问题。 |
| `resolve()` | `ModPlan` | `selection` 是独立求解的完整目标名单，`changes` 是相对当前状态的开关变化，`resolution_issues` 记录求解冲突或轮数超限，`issues` 只记录静态加载问题。 |
| `enable()` | `ModEnablePlan` | 在当前选择上增量启用，保留所有已启用的包。 |
| `disable()` | `ModDisablePlan` | 在启停计划上增加 `impact`，只考虑已启用包。 |
| `disable_impact()`、`removal_impact()` | `DepImpact` | 返回受影响的依赖者 `affected` 和失去使用者的依赖 `orphaned`。移除分析还考虑禁用包。 |
| `add()` | `ModAddition` | `added` 列出待添加文件，`plan` 是扩展后的 `ModEnablePlan`，`plan.changes` 只列原有包的开关变化。 |
| `remove()` | `ModRemoval` | `removed` 列出拟移除文件，`impact` 给出影响，`selection` 和 `issues` 对应移除后的剩余包。 |

`plan.can_apply()` 检查计划是否通过求解和静态加载检查。`allow_issues=True` 只放行加载问题。这个方法只检查内存中的计划。

`manager.resolve(targets, max_cycle_rounds=128)` 只调整本次求解。`manager.enable(targets, recursive=True, max_cycle_rounds=128)` 和 `manager.add(paths, max_cycle_rounds=128)` 接受同一参数。省略或传 `None` 时使用默认上限。若 `plan.resolution_issues` 中出现 `ResolutionLimit(rounds)`，`rounds` 表示已尝试的轮数，当前方案仅供诊断。

`manager.iter_dependencies()` 和 `manager.iter_dependents()` 先校验全部目标，再按需逐条返回 `DepDeclaration`。需要切片、计数或重复遍历时，可用 `list()` 收集结果。`manager.graph` 的同名方法接受精确模块名，正向查询也可以传入图中的包对象。

`ModSelection.enabled` 和 `disabled` 按发现顺序保存文件名，供加载和导出使用。`enabled_set` 和 `disabled_set` 按需生成并复用 `frozenset`，用于成员判断和集合运算。

`ModSelection.changes_from(previous)` 只比较两次清单中都存在的物理包。迁移旧调用时，完整名单改读 `plan.selection.enabled` 与 `plan.selection.disabled`，开关变化改读 `plan.changes.to_enable` 与 `plan.changes.to_disable`。只查询依赖关系和增删影响时可直接调用相应查询，不会执行版本求解或加载推演。

`ModInventory.occupied_filenames` 保存扫描时 `Mods` 下所有目录项的名称，新增预览按宿主文件系统的路径语义检查重名，并保留 `Cache` 和 `blacklist.txt`。`ModInventory.skipped_filenames` 和 `ModManager.skipped_filenames` 只保存读取失败后跳过的已安装包名，这些包不参与依赖解析。

`plan.resolution_issues` 中的每一项都是一组无法同时满足的约束（`ResolutionConflict`）或求解轮数超限（`ResolutionLimit`）。原先直接匹配 `ModConflict` 和 `ResolutionCycle` 的调用方改读冲突的 `rules` 和 `cycles`。目标、依赖和固定文件保存在 `requirements`，重名双方保存在 `duplicates`。候选和启用基准分别从 `manager.graph.providers(name)` 和 `manager.selection` 查询。详见[加载结果与诊断](everest-dep-loading.md#加载结果与诊断)。

`ModManager.from_game_dir()` 和 `manager.add()` 默认记录清单格式警告，遇到包或文本读取错误时抛出 `ModScanError`。传入 `on_error=errors.append` 时由调用方接收诊断。回调正常返回时，`MANIFEST` 阶段使用 dummy，`PACKAGE` 和 `TEXT` 阶段跳过该包。回调主动抛错则终止。已有清单快照可用 `ModManager.from_inventory(inventory)`。所有计划互相独立。`manager.selection` 是只读基准。用 `manager.with_selection(plan.selection)` 复用同一声明图并在新基准上继续规划，名单必须按发现顺序完整覆盖该清单。`plan.check` 保留已计算的加载顺序和诊断，查询无需重放。

只关心加载过程时，将扫描顺序的已启用包传给 `berries.game.mods.resolve_mod_loading()`，可分别查看首次资源扫描顺序 `mods`、成功注册的 `metadata` 和 `providers`、重名跳过的 `duplicates` 与仍被阻塞的 `issues`。详见 [Everest 依赖加载语义](everest-dep-loading.md)。

### 用 Berries 构建管理页

[只读示例](../examples/inspect_mods.py) 展示模块详情、依赖缺口、启用预览和冲突策略。在仓库根目录运行 `uv run --package berries python examples/inspect_mods.py GAME_DIR A --conflicts-with B`。加 `--disable-other` 会预演关掉 B 并保留其余已启用文件。若保留的 C 仍需 B，示例会显示受阻原因。是否连带禁用 C 由调用方决定。示例不会写入名单或改动 Mod 文件。

```python
view = manager.inspect()
for entry in view.providers('Example'):
    row = view[entry]
    print(row.filename, row.enabled, row.loaded)
    for dep in view.dependencies(entry):
        print(dep.name, dep.dependency.version, dep.current_version, dep.state)
    print(view.dependents(entry, scope='enabled'))
    print(view.issues_for(entry, recursive=True))
```

- `view.modules` 按发现顺序列出所有清单条目。文件开关对应 `row.enabled`，条目是否注册对应 `row.loaded`，两者可能不同。`view.duplicates` 包含所有重名候选，即使它们没有同时启用。空数组清单没有模块行，物理包仍在 `manager.mods`。
- `view.dependencies(provider)` 给出该条目的全部直接声明，包括可选项与引擎。每个 `DepStatus` 同时保留原声明、有效名称、候选、兼容候选、实际提供者和版本。状态包括 `satisfied`、`assumed`（没有提供引擎版本）、`missing`、`disabled`、`version`、`blocked`。可选项的缺失可供展示，不会因此新增加载错误。
- `view.dependents(provider)` 反查可使用该候选的声明，默认只含必需项。返回值保留每次声明，计算独立引用者数量可按 `source` 去重。`scope` 可以为 `installed`、`enabled` 或 `loaded`。前两者限定声明方，最后一种要求引用双方实际注册且提供者绑定一致。`view.roots(scope=...)` 查该范围内没有必需引用者的条目，封闭环可能没有顶层条目。
- `view.missing` 只含物理缺失的必需项。`view.gaps()` 还包含已安装但均不兼容的要求。它们都保留每个来源的版本，不能把多个版本要求简单合并为最大值。`view.orphans(['Example.zip'])` 按指定移除文件预演，给出可能孤立的文件及其原来被引用的原因；`scope='enabled'` 仅考虑启用范围。未提供移除目标时不会凭名称推荐删除。
- 切换视图时可用 `manager.with_selection(plan.selection).inspect()`。复用同一份视图查询详情无需重新扫描、加载或求解。文件变化后应更新清单。预设持久化、弹窗、下载、安装、替换和卸载均由下游负责。

### 组合目标和冲突策略

```python
from berries.game.everest import Dependency, Version
from berries.game.mods import ModConflict

helper = Dependency(name='Helper', version=Version.parse('1.2'))
rule = ModConflict(('Example', helper, 'Other'), '这三个模块不宜同时启用')
warnings = view.conflicts([rule])
plan = manager.resolve(
    ['Example', helper], keep_enabled=['Tool'], keep_disabled=['file:Old.zip'], conflicts=[rule]
)
```

`ModConflict` 要求全部成员同时存在才命中。字符串默认指精确模块名，文件用 `file:` 指定。版本条件沿用 Everest 兼容语义。未装模块名可以作为 `Dependency` 传入求解以获得结构化缺失诊断，普通字符串仍会校验是否为已知目标。仅调用 `view.conflicts()` 不改变计划，也不会让检查失败。把规则传给 `resolve()` 才会约束结果。预览后的规则可用 `rule.matches(manager.graph, plan.selection.enabled_set)` 检查。警告、自动禁用哪一方以及是否确认均由调用方选择。

`resolve()` 从空集合求解，`keep_enabled` 是额外必选目标，不会默认保留当前启用范围。需要保留特定版本时请按文件指定。组合多次预览时检查每一步的求解状态和最终目标是否仍满足，按 `final.selection.changes_from(manager.selection)` 计算总差量。

## 查找和读取一张地图

先用 `examples/list_maps.py GAME_DIR` 列出最终 SID 和 side，再指定目标：

```sh
uv run --package berries python examples/inspect_map.py "D:/Games/Celeste" "Celeste/1-ForsakenCity" --side A
```

核心组合如下；其中 `level` 来自 `catalog.campaigns` 中某个 Campaign 的 `levels`：

```python
from berries import GameInstallation, LevelSide, classify_map_entities
from berries.entities.config import load_default_entity_rules
from berries.game.map_data import load_map_data

game = GameInstallation(game_dir)
catalog = game.load_catalog()
map_file = level[LevelSide.A]
data = load_map_data(map_file)
rules = load_default_entity_rules()
for entity in classify_map_entities(data, rule_set=rules):
    print(entity.room, entity.name, entity.entity_id, entity.kind)
```

`Map` 表示绑定读取来源的具体 `.bin` 文件。`VanillaMap` 从原版 Content 读取，`ModMap.mod` 始终是物理包 `LocalMod`。直接调用 `LocalMod.iter_maps()` 即可读取单包地图。已有扫描快照时可用 `ModMap(file_path, snapshot.mod)` 绑定 `snapshot.map_files` 中的文件。`Level` 将一至三个 Map 组装为 A/B/C 面并提供最终 SID；`Campaign` 将 Level 按地图集组织。只有读取所选地图时才解析其二进制内容。

需要清单、Collab ID 或扫描时读取的语言时，使用 `snapshot = catalog.mod_for(map_file)`。查询按物理包路径在当前目录的 `catalog.loaded_mods` 中查找，包含被覆盖地图的来源。原版地图或该目录未加载的包返回 `None`。即使文件路径相同，不同目录快照也可以返回不同的扫描结果。`snapshot.dialogs` 保留扫描的语言范围，`map_file.mod.dialogs` 则按需访问物理包。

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

`serialize()` 保留节点中的空白、注释、控制命令拼法和末尾空行，统一用 LF 拼接。编码和 BOM 交给文件 I/O。花括号命令使用 `Command`，方括号头像语法使用 `PortraitDisplay`，例如 `dialog.PortraitDisplay('madeline ', dialog.ref('FACE'))`。两种节点都可以包含引用。`rename()` 和 `rename_many()` 支持原地修改 `Document` 或 `Dialog` 的定义与引用。批量替换接收 `CaseFoldDict` 或 `FrozenCaseFoldDict`，全部按修改前的名称匹配，目标键冲突时按数据映射的原迭代顺序以后者为准。直接改 `entry.key` 只改定义。

只提取数据时使用 `loads()` 或 `load()`，它们和 `load_dir()` 都接受 `mode`。`'raw'` 保留值行空白、续行缩进及空首行。`'normalized'` 处理空白、头像简写、转义和隐式换页。`'resolved'` 再展开引用，缺失引用和循环回边使用 `[XXX]`。默认的 `'cleaned'` 最后清除控制命令，`{n}` 输出 LF，`{break}` 输出 FF。若需要与 Everest 的 `Language.Cleaned` 一样把两者都表示为 LF，可在 `'resolved'` 后显式传 `newpage='\n'`。键匹配沿用 `casefold()`，部分 Unicode 键与 .NET `OrdinalIgnoreCase` 有差异。

多目录读取先合并原始或规范化后的定义，再展开引用。这样引用可以找到其他来源的定义，并使用最终覆盖值。`normalize()`、`resolve()` 和 `clean()` 各自处理一个字符串，对应的 `_all` 函数原地处理一个语言映射。

从 SID、地图文件或地图集目录派生查询键时使用 `berries.game.dialog_keys`。例如，`dialog_keys.map_file_key(ContentPath('Maps/Author/Pack/A.bin'))` 得到 `Author_Pack_A`。查询已组装的章节和地图集时直接使用 `Level.dialog_key` 和 `Campaign.dialog_keys`。

`dialog.load_dir()` 接受任意名称且满足 `berries.filesystem.ReadablePath` 协议的目录。按游戏规则查找拼写精确的 `Dialog` 目录时，使用 `content.iter_dialog_files(root)`。协议只需要 `name`、`exists()`、`is_dir()`、`is_file()`、`iterdir()` 和 `read_bytes()`，无需继承基类。自定义后端用 `OSError` 表示访问失败。读取失败默认抛出 `DialogReadError`。传入 `on_error` 时，回调返回后继续读取其他语言，回调自身的异常直接传播。

`DialogReadError.path` 指向出错的目录或文件，`cause` 保留原始异常。原生目录使用宿主平台的纯路径，具名 ZIP 使用 `CompositePath`，例如 `Example.zip!/Dialog/English.txt`。匿名 ZIP 保留完整的归档内路径。自定义目录只提供自身名称时，错误位置形如 `Dialog/English.txt`。若需要标识多个内存来源，调用方可在回调中补充来源名称。

`load_files()` 按传入顺序读取文件，只要求 `fs.ReadableFile` 的 `name` 和 `read_bytes()`。`load_files()`、`load_dir()` 和 `dialog.merge()` 都返回可编辑的 `dict[str, Dialog]`。扫描报告的 `ScannedMod.dialogs` 使用 `frozendict[str, FrozenDialog]` 保存各语言的原始定义快照。

读取接口收到未知的 `mode` 时会在读取前抛出 `ValueError`。引用解析沿用 `[XXX]` 截断循环。循环的展开结果可能随起点和遍历顺序变化，单字符串的 `resolve()` 与逐键的 `resolve_all()` 可能得到不同结果。

只写定义映射时用 `dumps(data)` 或 `dump(data, stream)`。默认保留值文本且不额外追加末尾换行。可显式指定续行缩进、分隔符、输出键拼写和排序。要在 Raw 或 Normalized 数据中统一头像的书写形式，可指定 `portrait='display'` 或 `portrait='command'`。可能改变语义的转换保留原拼法。

```python
from berries.game import dialog

merged = dialog.merge(dialog.load_dir(directory, mode='normalized') for directory in directories)
for entries in merged.values():
    dialog.resolve_all(entries)
    dialog.clean_all(entries)
```

### 按需访问本地 Mod 与原版 Dialog

`LocalMod(path)` 接受目录或 ZIP 路径，构造时不扫描安装目录。用 `read_manifest()` 和 `read_collab_id()` 分别读取清单与合集标识，缺失时返回 `None`。`iter_maps()` 按发现顺序产生绑定到这个来源的地图，无需预先读取清单、Dialog 或地图布局。遍历 ZIP 时在迭代结束或生成器关闭时释放归档。原版的对应入口是 `game.vanilla`，也可以直接用 `VanillaContent(content_dir)`。

已有清单文本时直接调用 `berries.game.mods.parse_manifest(text)`，无需提供包路径。`LocalMod.read_manifest()` 遇到解码或解析错误时，用 `add_note()` 在原异常上附加实际文件位置，包括 ZIP 内的成员名。批量扫描时从 `ModScanError.path` 和 `file_path` 读取来源。

从 `berries.game.mod_scan` 导入 `ModScanner`。`scan_manifests()` 读取包括禁用包在内的清单，返回 `ModInventory`。单包调用 `read_installed_mod(path)` 返回 `InstalledMod`，`is_archive` 记录扫描时的来源类型。目录组装需要 `scan()` 返回的 `ModScanReport`，传入清单快照会抛出 `TypeError`。`ModScanner.read_mod(path)` 成功时返回 `ScannedMod`，`ModScanReport.mods` 中的每一项也是这个类型。`snapshot.manifest`、`collab_id`、`map_files` 和 `dialogs` 保留扫描当时读取的内容。`snapshot.mod` 是绑定到该路径的 `LocalMod`，可用 `snapshot.mod.open_root()` 重新打开包。`snapshot.mod.dialogs` 独立按需加载，已有的扫描快照不会随文件变化而更新。报告 JSON 仍在每项顶层导出 `path` 和由路径派生的 `filename`，不包含资源对象及其缓存。

读取 `CollabUtils2CollabID.txt` 时会去除 UTF-8 BOM 和首尾空白。文件缺失时静默返回 `None`。空白 ID 返回 `None` 并警告，多行 ID 统一换行为 LF、保留全部行并警告。`LocalMod.read_collab_id()` 通过日志报告。`ModScanner` 可用 `on_collab_id_notice(path, issue, disabled)` 接收 `empty` 或 `multiline`，未提供回调时也使用日志。两种提示都允许扫描继续，读取或解码失败仍由 `on_error` 处理。

```python
from pathlib import Path

from berries import GameInstallation, LocalMod, Localizer
from berries.game import dialog

game = GameInstallation(Path('Celeste'))
mod = LocalMod(game.path / 'Mods' / 'Example.zip')
catalog = dialog.Catalog.merge([game.vanilla.dialogs, mod.dialogs])
catalog.preload(['zh-cn', 'en'])
print(Localizer(catalog, 'zh-cn').get('TITLE'))
```

`dialog.DialogEntries` 表示单种语言的文本条目，按 Dialog key 查询。`dialog.DialogDefinitions` 按语言代码组织这些条目。`dialog.Catalog.from_raw()` 和 `dialog.merge()` 都能接收普通嵌套字典。已有原始定义时，可用 `catalog = dialog.Catalog.from_raw({'en': {'TITLE': 'Title'}})` 创建查询视图。

`berries.game.localizer.LocalizedDialogs` 表示供 `Localizer` 查询的多语言文本。查询顺序是 `dialogs[lang][key]`，语言代码精确匹配，内层 Dialog key 忽略大小写。例如，`catalog['en']['title']` 会找到上面的 `TITLE`。也可直接传入以语言代码为键、以 `CaseFoldDict[str]` 或 `FrozenCaseFoldDict[str]` 为值的映射。`Localizer` 借用传入的映射，不转换普通字典。要查看同一个键在各语言下的文本，可用 `Localizer(catalog).translations('TITLE')`，返回的 `Translations` 以语言代码为键。

`dialog.Catalog` 是按语言求值的只读映射。列出语言、检查成员和求长度只发现文件。首次查询 `catalog['en']` 会读取所有来源的英语定义，按传入顺序覆盖，再统一规范化、展开引用和清理命令，返回缓存的 `FrozenDialog`。缺少语言时下标查询抛出 `KeyError`。`preload(languages)` 忽略缺少的语言，同一来源的一批语言共用一次打开操作，省略参数时加载全部语言。

`Catalog.merge()` 组合来源时不读取文本。组合视图共享原始定义缓存，各自在自己的覆盖环境中求值。组合顺序由调用方指定，需要按完整依赖关系加载时使用 `game.load_catalog()`。扫描与原版读取仍按指定语言收集原始定义并报告错误，`CampaignCatalog.dialogs` 在已有快照上按语言求值，查询时不会重开游戏文件。

已有可重复读取的文件可直接传入 `dialog.Catalog(files)`。文件依赖打开的会话时，使用 `Catalog.from_opener(open_files)`，其中无参函数每次返回一个借出文件集合的上下文管理器。已有原始定义时使用 `Catalog.from_raw(data)`。直接读取本地来源时，文件错误在首次需要相应数据时报告。语言列表和成功读取的定义会缓存，源文件变更后请重新构造来源对象。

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

自定义 `ModSave` 用 `ClassVar[str]` 声明 `mod_name`。可配合 `XmlFile`、`YamlFile` 和通用的 `TextDocIOMixin`，也可以直接实现接收路径的 `read()`。`slot.mod()` 和具体格式的 `read()` 都能检查必选参数、参数类型和关键字拼写，并推导出具体存档类型。

```python
from typing import ClassVar, Self

from berries.game.saves import SaveSlot
from berries.game.saves.files import ModSave
from berries.text_doc_io import TextDocIOMixin


class ExampleSave(TextDocIOMixin, ModSave):
    mod_name: ClassVar[str] = 'Example'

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
title = localizer.level_name(level)
if title is None:
    title = localizer.level_fallback(level)
asyncio.run(MapPreview(map_file, layout, title=title, dialogs=catalog.dialogs).preview())
```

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

`load_catalog()` 遇到清单格式错误时默认警告并以 dummy 身份加载资源。其他扫描错误和原版 Dialog 读取错误默认抛出异常。需要继续并保留部分结果时，可显式传入 `on_scan_error` 与 `on_error` 回调。

```python
scan_errors = []
dialog_errors = []
catalog = game.load_catalog(on_scan_error=scan_errors.append, on_error=dialog_errors.append)
```

回调返回表示接受继续；回调抛出则中止。错误对象保留来源和原因，应用负责展示，不应丢弃列表后将部分结果描述为完整加载。`catalog.issues` 另行记录依赖、保留地图集身份和隐藏设置等已读取内容的领域问题，与读取错误不是同一来源。单图读取失败以 `ValueError` 报告，配置加载也可能失败；应在应用边界处理，避免把失败当成空地图。

`load_map_data()` 内部按上下文打开并关闭来源。需要文件流时使用 `with map_file.open() as file`，可直接调用 `file.read()` 或传给 `MapData.read(file)`。需要条目路径或 ZIP 元数据时，使用 `with map_file.open_root() as root` 打开来源，再用 `root / map_file.file_path` 定位条目。也可用 `LocalMod.open_root()` 打开指定 Mod，或用 `berries.game.content.open_root(path)` 打开任意内容目录或 ZIP。根与子路径共享外层上下文内打开的 ZIP。用 `with (root / file_path).open() as file` 打开成员流，退出内层上下文只关闭该流。

`berries.filesystem.FileSystemPath` 是 `Path | ZipPath`。目录使用原生 `Path`，保留宿主写入能力。读取外部提供的游戏资源名时先用 `ContentPath(raw_name)` 校验，再拼接到根。虚拟路径和校验规则从 `berries.game.content` 导入。通过 `content.find_exact_child(root, 'Maps')` 按实际拼写查找直接子项；`content.iter_map_files(root)` 产出相对于内容根的地图路径，包含可见的子目录地图。`content.iter_dialog_files(root, languages=...)` 按来源顺序产出语言文件，可在内容根打开期间交给 `dialog.load_files()` 读取。Mod 文本需要保留原始换行并处理 UTF-8 BOM 时使用 `path.read_text(encoding='utf-8-sig', newline='')`。

通用 `berries.filesystem.open_fs()` 保留 ZIP 原始名称。需要 Everest 的成员选择规则时使用 `content.open_root()`。已有 `ContentZipFile` 时可用 `with content.open_zip_root(archive) as root` 借用归档，并通过 `archive.member_index.invalid_paths` 检查跳过的成员。调用方负责关闭借出的归档。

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

`GameInstallation` 和 `VanillaContent` 是按实例区分的资源访问入口，比较安装位置时请比较 `.path`。同一安装对象复用 `game.vanilla` 及其 Dialog 缓存。重新构造安装对象会获得独立的缓存。`load_catalog()` 每次返回本次加载的结果，不自动跟踪文件变化。

目录与 ZIP 的内容条目都支持 `entry.open(mode='r', buffering=-1, encoding=None, errors=None, newline=None)`。默认打开文本流，`'rb'` 打开二进制流。ZIP 已自行缓冲解压，显式指定大于 1 的 `buffering` 会在其上加一层读取缓冲。
