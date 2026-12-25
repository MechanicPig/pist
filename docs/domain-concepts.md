# Berries 领域概念

**Mod 是模组地图的来源，Campaign 是游戏中的地图集。** 一个 Mod 可以向多个 Campaign 提供地图，同一个 Campaign 的地图也可以来自多个 Mod。两者通过具体的地图文件 `Map` 联系起来。

| 要做的事 | 使用的标识 | 示例 |
| --- | --- | --- |
| 启用或禁用一个 Mod | `Mods` 下的 ZIP 文件名或目录名 | `North.zip` |
| 查找依赖的提供者 | 模块名，必要时附带版本要求 | `NorthMaps` |
| 打开指定来源的地图 | 来源和虚拟资源路径 | `North.zip` 中的 `Maps/North/Ridge/1A-Pass.bin` |
| 查找地图集 | LevelSet 名称 | `North/Ridge` |
| 在指定存档分区中查找某一面的进度 | 关卡 SID 和面别 | `('North/Ridge/1A-Pass', LevelSide.B)` |

## Mod 与模块

在 Berries 的本地管理接口中，`mod` 指模组（Modification），`module` 指模块（Module）。代码中保留 `module` 的完整拼写。CLI 的 `--file` 指定 Mod 文件名或目录名，`--name` 指定模块名，两者都区分大小写。

| 概念 | 含义与关系 |
| --- | --- |
| Mod（模组） | 一个 ZIP 或目录，整体启停。`LocalMod` 绑定本地路径，`ModInfo` 保存清单和来源类型，`ModSnapshot` 还保存扫描到的地图路径、Dialog 和合集标识等内容。 |
| Manifest（清单） | 通常来自 `everest.yaml`，按顺序保存零条或多条模块声明。合法的空清单 `[]` 没有模块。扫描器遇到缺失、空白或格式错误的清单时会生成占位声明。 |
| Module（模块） | Everest 按模块检查依赖并注册。`ModuleMeta` 是一条完整声明，对应 Everest 的 `EverestModuleMetadata`。`Name` 是注册名，多个 Mod 可以提供同名候选。 |
| `Provider`（提供者） | 标记某条模块声明来自哪里。`Provider(mod, index)` 用 `ModInfo` 和从零开始的清单序号定位，即使同一清单中有重名条目也能区分。 |
| `ModuleSpec`（模块要求） | 模块名和可选版本，供依赖声明、求解目标和冲突规则使用。版本按 Everest 的兼容规则匹配。 |
| `DepDecl`（依赖声明） | 记录哪个提供者声明了什么要求，以及依赖是否可选。`Dependency` 表达经过 Everest 别名规则解释后的依赖，例如清单里的 `EverestCore` 按 `Everest` 查询版本。 |

`ModInfo.module_names` 按清单顺序列出所有模块名，保留重复项。`ModInfo.primary` 取首条声明，空清单时为 `None`。使用 `primary` 是因为 Everest 用首条声明标记这个 Mod 的资源来源。它不保证最先加载，也不表示代码入口。

以 `ModSnapshot` 对象 `mod` 为例，`mod.filename` 用于启停，`mod.primary.name` 是首个模块的注册名。Pist 记录中的 `mod_name` 是 GameBanana 作品名，这三个名称可以各不相同。

**已安装、已启用和已加载是三个不同状态。** `ModInventory.mods` 收录扫描得到的 Mod，包括已禁用的 Mod 和使用占位声明的 Mod。`ModSelection` 按文件名记录开关。`ModuleState.enabled` 取自所在 Mod 的开关，`loaded` 表示该条目在静态推演中成功注册。

同一 Mod 可以只加载部分模块。首个通过检查的条目触发整个 Mod 的资源扫描，其他条目共用这次扫描。Berries 不执行 DLL，清单条目与运行时 `EverestModule` 实例也不保证一一对应。

详见 [Mod 管理接口](berries-usage.md#管理本地-mod)和 [Everest 加载语义](everest-dep-loading.md#mod模块与清单)。

## 地图集、关卡与地图

| Berries 概念 | 游戏或文件格式中的对应概念 | 含义与关系 |
| --- | --- | --- |
| `Campaign`（地图集） | LevelSet | 组织一组关卡。Mod 地图集按完整目录分组，例如 `Maps/North/Ridge` 对应 `North/Ridge`。 |
| `Level`（关卡） | Area | `Level.sid` 是关卡的字符串标识。一个关卡包含一至三张地图，从 A 面开始连续排列，各面共享 SID。 |
| `LevelSide`（面别） | Mode | A、B、C 面分别对应索引 0、1、2，存档中的名称为 `Normal`、`BSide`、`CSide`。 |
| `Map`（地图文件） | 某一面的 `.bin` 资源 | 同时绑定来源和虚拟路径。`VanillaMap` 来自原版 Content 目录，`ModMap` 来自 `LocalMod`。`level[side]` 取得对应的地图。 |
| `MapData`（地图数据） | BinaryPacker 地图树 | 读取文件后得到的内容，独立于文件来源。`MapData.package` 是 BIN 内的字段，不能用来定位 Mod。 |
| Room（房间） | BIN 的 `levels` 下的 `level` 节点，游戏中的 `LevelData` | 一张地图可以包含多个房间。谈论 BIN 节点时用“房间”，避免与 Berries 的关卡 `Level` 混淆。 |

`CampaignCatalog` 汇总一次加载得到的地图集。多个 Mod 提供相同虚拟路径的地图时，按资源加载顺序由后者覆盖前者，`catalog.overrides` 保留覆盖关系。组装关卡时使用生效的地图。要追溯具体文件的来源，查看 `ModMap.mod` 或调用 `catalog.mod_for(map_file)`。

**Collab（合集）可以跨多个地图集。** 启用并加载 CollabUtils2 后，Berries 根据 Collab ID 识别合集。常规列表展示 `<CollabID>/0-Lobbies` 对应的 `CollabHubCampaign`，其余 `CollabSubCampaign` 收入 `hidden_campaigns`。隐藏只影响展示分组，不能据此判断 Mod 是否启用。

详见 [地图文件到分面的组装](path-identity-semantics.md#mod-地图文件到分面的组装)、[地图元数据](map-metadata.md)和[房间原名与运行时房间名](path-identity-semantics.md#房间原名与运行时房间名)。

## 两个 Mod 如何共同提供一关

假设下列两个 Mod 都已启用，且没有其他来源覆盖或隐藏这些地图。

| Mod | 清单中的模块，按声明顺序 | 提供的地图文件 |
| --- | --- | --- |
| `North.zip` | `NorthStats`、`NorthMaps` | `Maps/North/Ridge/1A-Pass.bin`、`Maps/North/Lake/1-Dock.bin` |
| `Night.zip` | `NightRoutes` | `Maps/North/Ridge/1B-Pass.bin` |

若只有 `NorthStats` 缺少必需依赖，`NorthMaps` 仍可触发 `North.zip` 的资源扫描。此时 `North.zip` 的 `primary.name` 仍为 `NorthStats`。下面按地图集、关卡 SID、面别列出组装结果。

```text
North/Ridge
└── North/Ridge/1A-Pass
    ├── A  1A-Pass.bin  (North.zip)
    └── B  1B-Pass.bin  (Night.zip)
North/Lake
└── North/Lake/1-Dock
    └── A  1-Dock.bin   (North.zip)
```

查看 B 面时，文件来自 `Night.zip`，关卡 SID 仍取 A 面的 `North/Ridge/1A-Pass`。若禁用 `North.zip` 后重新组装，孤立的 `1B-Pass.bin` 会在 Berries 中独立成关，SID 变为 `North/Ridge/1B-Pass`，占用新关卡的 A 面。因此，单个文件名只能提供候选身份，查询进度应使用组装后的关卡和面别。

## 存档与身份

存档中的**地图集名称** `CampaignProgress.name` 取非空关卡 SID 最后一个 `/` 之前的完整文本。没有 `/` 时取空字符串。原版已映射的 SID 如 `Celeste/1-ForsakenCity` 归属 `Celeste`。本地化标题、Mod 文件名和模块名都不能代替这项标识。

`CampaignProgress` 按 SID 组织 `LevelProgress`，每个面的位置对应一份 `MapProgress`。存档可以为尚无地图文件的面保留进度槽位。活动区和回收区可以有同一 SID 的不同历史，查询时要确定分区。

| 引用 | 保存的内容 | 适用场景 |
| --- | --- | --- |
| `LevelRef` | `(Level, LevelSide)` | 已有关卡对象，按面别取得 `level[side]`。 |
| `MapKey` | `(sid, LevelSide)` | 已知关卡身份和面别，查找对应进度。 |
| `MapRef` | 数字 ID、可选 SID 和面别 | 对应游戏存档的 `AreaKey`，可在身份明确时解析为 `MapKey`。 |

**独立模块存档与会话**按槽位和模块名定位。`ModSave.module_name` 对应 Everest 的 `Metadata.Name`。以槽位 2 的 `NorthMaps` 为例，独立存档为 `2-modsave-NorthMaps.celeste`，独立会话为 `2-modsession-NorthMaps.celeste`。

详见 [SID 到 LevelSet 的归属规则](path-identity-semantics.md#sid-到-levelset-的归属规则)、[存档容器与成员关系](saves-containers.md#分区引用与修改入口)和[独立 Mod 会话文件组](saves-domain-api.md#独立-mod-会话文件组)。
