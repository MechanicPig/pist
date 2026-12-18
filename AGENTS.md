# Pist 协作指南

Pist 用于扫描本地 Celeste 与已启用 Mod，辅助记录地图初见数据、校正路线和可收集物统计，并将确认后的记录同步到腾讯智能表格。无法确认的实体或属性不得自动计入结果。

## 动手前

- 修改前先检查工作区，按下方 Git 约定处理上一个主题。只改当前任务相关的文件，不覆盖、重置或提交用户的无关改动。
- 修改或审查 Python 源码、测试和示例时，按改动查阅 [Python 约定](skills/pist-development/references/python.md)。单纯调整命名、类型或导入时可直接读对应小节。
- 代码审查、跨模块重构，以及涉及外部解析、数据与协议边界、持久化、性能、缓存、并发、交互状态或具体业务领域的开发，先读 [pist-development](skills/pist-development/SKILL.md)，按风险和领域选读命中项。已读内容无需重复加载。
- 判断未知 Celeste 地图实体是否为草莓、月莓、特殊草莓、磁带或水晶之心并考虑新增精确规则时，先读 [celeste-collectible-entity-analysis](skills/celeste-collectible-entity-analysis/SKILL.md)。
- 比较或派生路径、SID、Dialog key、扩展名等外部标识前，先查[路径与标识符比较语义](docs/path-identity-semantics.md)。

## 工程约束

- 使用 Python 3.15 及以上版本，新增或修改文本文件时使用 UTF-8。用 `uv` 管理依赖、虚拟环境和锁文件。确认标准库和既有依赖无法合理解决问题后，再用 `uv add` 或 `uv add --group dev` 新增依赖，不要手改 `uv.lock`。
- 公共包在 `berries/src/berries/`，个人应用在 `pist/src/pist/`。各包测试在各自的 `tests/`，架构验证在 `tests/test_arch.py`，共享工厂在 `tests/test_support/`，扫描合成数据在 `berries/tests/data/`。可复用技能放在 `skills/`，设计与分析文档放在 `docs/`。
- Berries 提供可复用的游戏数据读写与解释能力，Pist 组合个人策略。公共模块和数据模型不依赖 UI。活动代码不得依赖 `pist/src/pist/archive/`，恢复休眠子系统前先评估边界并迁回活动领域。详见[模块归属](docs/module-ownership.md)。
- 网络、凭证、游戏文件与 SQLite 的访问边界应可替换、可诊断，避免泄露凭证。地图预览服务仅监听 loopback。
- 每次新增一项完整能力后，主动检查它是否让现有模块混入新的稳定职责、让 `__init__.py` 承担实现细节，或使浏览器协议的两端失配；满足任一情况时，应在同一任务中拆分，或在交付时说明暂不拆分的原因与后续边界。

## 数据与文件安全

- 源码工作区默认共用仓库根目录的 `.pist/`。涉及包内资源、安装模式或目录覆盖时查阅[数据与运行目录](skills/pist-development/references/runtime.md#数据与运行目录)。
- 变更 SQLite 表、字段或其语义前，先列出 schema diff 和当前本地数据迁移方案，取得用户确认。迁移前确认没有进程占用对应的 `.pist/*.sqlite3`。
- 内部开发阶段变更本地数据路径或 schema 时直接迁移现有开发数据并删除旧实现。除非用户明确要求兼容，不在源码中保留一次性迁移、旧路径探测、双读或运行时兼容层。
- 不手改 `local-data.sqlite3` 及由 `uv`、测试、构建、扫描命令或 TUI 生成的文件。共享规则和模板是受版本控制的源数据，修改时通过审查流程或配套测试验证，使用 Git 审阅和恢复变更。
- 临时诊断、检查或全量扫描脚本放入 `.pist/scripts/`。需要拉取公开参考代码库时，统一浅克隆到 `.pist/references/`；该目录仅用于研究和对照，不纳入项目包或测试输入。
- 主动清理文件或目录时统一移入系统回收站，不使用永久删除命令；回收站由用户自行清空。无法移入系统回收站时，移动到仓库内 `.pist/recycled/` 下的独立位置保留，不覆盖已有内容，由用户最终清理。操作前核实准确路径，不跟随符号链接扩大范围；操作后说明移走的内容及其去向。此约定针对文件清理，不改变正常源码编辑或 pytest 等工具自身的临时文件生命周期。

## 文档编写约定

- 修改 `README.md` 前须获得用户明确允许；主 README 是项目门面，保留必要的功能介绍与上手步骤，不堆叠实现、测试或交互细节。修改 CLI 参数、命令语义或用户可见工作流后，若需更新 README，先向用户说明并请求允许；若改变了技能涵盖的工作流，也同步更新对应 `skills/*/SKILL.md`。
- 当前指南、约束、API、TODO 和进行中的设计放在 `docs/` 根目录。已完成且结论仍有效的总结放在 `docs/finished/`，已被取代的历史文档放在 `docs/archive/`。移动文档时同步更新状态、索引和引用链接。
- 中文 Markdown 每个自然段或列表项的连续正文保持一行，段间空行，使用软换行。保留列表层级、表格、代码块和有意的换行。合并段落时保留原措辞和必要的中英文、行内代码间距。

## 修改与验证规则

- 按调用链选测，行为变更补回归，代码改动运行 Ruff 和 Pyright。跨领域协议或持久化变更影响面不明确、阶段集成及发布前做全量验证。
- 纯重命名或迁移核对静态引用、动态调用、测试替换点以及输入输出、异常、副作用和时序。确认行为不变时做专项验证即可，无法确认时按影响面不明确处理。
- 修改导入时运行[导入检查](docs/testing.md#导入约定)。修改 Textual UI 或 TCSS 时遵循[界面约定](skills/pist-development/references/runtime.md#textual-界面)，至少运行对应 UI 测试。涉及布局、焦点或浏览器预览时再人工验证关键交互。
- 测试临时文件、隔离环境和验证产物统一放在 `.pist/tests/`，运行前确保目录存在。普通测试复用 `.pist/tests/pytest`，高权限测试只用 `.pist/tests/pytest-admin`。专用目录用完及时清理，高权限目录由对应高权限进程清理。不得改权限或反复换目录绕过问题。
- 同一工作树同一时间只允许一个会话执行测试。跨会话并发用独立工作树。专项测试默认串行，全量用 xdist，排查顺序或并发问题用 `-n 0`。详见[测试维护](docs/testing.md)。

## 常用命令

```sh
uv sync --all-packages --frozen --inexact
uv run --package pist pist --help

# 专项验证时指定测试文件
uv run --all-packages pytest pist/tests/test_save_switch.py --basetemp .pist/tests/pytest
uv run --package berries --group dev pytest berries/tests --basetemp .pist/tests/pytest
uv run --all-packages python tests/check_imports.py

# 完整验证
uv run --all-packages pytest -n auto --dist worksteal --basetemp .pist/tests/pytest
uv run --all-packages ruff check berries pist tests examples
uv run --all-packages ruff format berries pist tests examples
uv run --all-packages pyright
uv build --all-packages --out-dir .pist/build
```

## Git 提交与发布

- 提交信息保持 Conventional Commits 格式，但说明文本使用中文，例如：`fix: 修复草稿字段回读`。
- Codex 协作提交使用仓库本地别名 `git codex-commit`，沿用仓库配置的用户身份作为作者和提交者，并添加 `Co-authored-by: Codex <noreply@openai.com>`；不改写作者身份，不重复添加共同作者 trailer。首次克隆时使用 `git config --local alias.codex-commit 'commit --trailer "Co-authored-by: Codex <noreply@openai.com>"'` 配置入口。
- 若本次主题与上一次尚未提交的修改不同，先验证并提交上一主题，再开始本次修改。通过适用验证后默认主动提交当前主题，无需等待用户再次要求。不提交未验证的中间状态，未能提交时说明原因。
- 若当前修改与最近一次提交属于同一主题，且该提交尚未推送、合并不会混入其他主题或用户无关改动，可以使用 `git commit --amend` 合并，并按最终变更更新提交说明；否则创建新提交。
- `main` 只接收面向发布的压缩提交，`dev` 保留细粒度历史。发布压缩提交按变更内容选择 Conventional Commits 类型：新增功能用 `feat:`，纯修复用 `fix:`，仅更新版本号、锁文件或发布说明等发版操作时用 `chore(release):`。标题概括主要变化，正文记录版本号和其他变更。除上述同主题的本地最新提交合并外，未经用户明确要求，不执行推送、强制更新、重写分支或破坏性 Git 操作。
