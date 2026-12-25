---
name: pist-development
description: "用于 Pist 和 Berries 的 Python 开发、重构与代码审查。按任务查阅编码约定、运行与验证要求，以及游戏数据、存档、记录同步和界面等领域契约。"
---

# Pist 开发与审查

先确认[项目约定](../../AGENTS.md)和工作区状态，已读内容无需重复加载。从真实入口追到调用方、实现和测试，明确谁提供输入、谁拥有状态、哪一步产生可见副作用。纯文案、格式化、TCSS 外观微调及已确认行为不变的局部机械调整可跳过调用链追踪。焦点、可达性、拖动和取消涉及行为。

## 动手前选读

按改动涉及的**代码、风险和领域**选择下表所有命中项，只读相关章节。追踪中发现新的入口或边界，先补读再继续。专项审查也按此选择领域资料。

| 改动触及 | 必读内容 |
| --- | --- |
| Python 源码、测试或示例 | [Python 约定](references/python.md)中对应的命名、导入、类型或可变性小节。递归类型与哨兵推断问题见 [Pyright 与 sentinel](references/python.md#pyright-与-sentinel) |
| 公共接口、模型、依赖方向、跨模块迁移、替换旧实现 | [设计与边界](references/design.md)的“接口与状态归属”，跨包再读[模块归属](../../docs/module-ownership.md)对应部分 |
| 外部输入、持久化、校验、诊断、回调或失败恢复 | [设计与边界](references/design.md)的“边界、数据与错误” |
| 路径、扩展名、SID、Dialog key 等标识的派生、比较、去重或索引 | 按[路径与标识符比较语义](../../docs/path-identity-semantics.md)中的实现与平台证据选择 `Path`、`PurePosixPath` 或字符串匹配。`casefold()` 仅用于明确的非身份语义 |
| 包内资源、用户数据与路径覆盖 | [数据与运行目录](references/runtime.md#数据与运行目录) |
| 慢操作、性能分析、批处理、缓存、资源生命周期、并发、后台任务或在线验证 | [运行与验证](references/runtime.md)对应章节 |
| Textual、TCSS 或交互状态 | [Textual 界面](references/runtime.md#textual-界面)，涉及交互行为时再读[后台任务与交互](references/runtime.md#后台任务与交互) |
| Berries CLI 入口、Mod 求解选项、参数转换、用户和项目配置及工作目录 | `berries --help` 和对应子命令的 `--help`、[运行与验证](references/runtime.md#数据与运行目录)和[游戏数据](references/game-data.md#mod-扫描catalog-与应用策略) |
| 游戏安装与版本检测、地图来源与组装、Mod 扫描、清单与依赖管理、声明图查询、Berries CLI 地图查询、模块求解和冲突规则、加载与启停预览、BinaryPacker、实体规则与收集品判定或归档 Lua 分析 | [游戏数据](references/game-data.md)对应章节 |
| Dialog 原文编辑、数据加载、覆盖、引用、语言选择和名称展示 | [Dialog](references/dialog.md)。排查跨 Mod 覆盖时查[来源查询](../../docs/berries-usage.md#查询-dialog-覆盖来源)和[加载策略](../../docs/berries-usage.md#加载顺序和自定义策略) |
| 存档定位、编解码、进度编辑、恢复或浏览投影 | [存档](references/saves.md)及其中指定的相关契约 |
| 实体收录、审查证据、分类、规则生成与发布 | [实体审计](references/entity-audit.md) |
| 记录、表格核对与恢复、编号、作者或日期 | [记录与同步](references/record-sync.md)对应章节 |
| 地图预览服务、静态资源、协议、导航、路线或回填 | [地图预览](references/map-preview.md) |
| 仓库级或专项代码审查 | 完整阅读[代码审查判定原则](references/code-review.md) |

## 实现与交付

- 用最小真实用法核对默认行为、定制策略和失败传播。外部语义查源码、协议或独立样本。分清读取到的事实、整合后的结果、应用展示与写回值，尤其检查空值、冲突、部分成功和重载。保留哪些差异由消费方的契约决定。
- 改动一条路径时检查同一语义的其他入口。追到最后一个消费者，确认新来源接管后清理旧逻辑、导出及失去用途的测试。新增或改变工作流、协议、模型、规则、缓存或跨模块状态后做轻量自审，局部修复无需展开整份专项清单。
- 按项目约定选择验证范围。自审覆盖**功能实现**的可见结果与失败行为、**代码质量**的类型与资源成本、**代码组织**的职责与依赖、**测试**的真实契约及遗漏组合。交付说明变化、验证和未证实部分。正式审查按上述四类报告。
