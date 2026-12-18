# Python 3.15 扫描快照评估

2026-11-05 完成第一轮评估与隔离实验。2026-11-21 验证了 Python 3.15 的锁定环境，将开发环境、CI 和发行包最低版本统一到 3.15，并迁移了 Mod 扫描和 Catalog 的发布快照。

Pyright 1.1.414 随附的 typeshed 给 `frozendict` 多声明了一个无参 `__init__`，会把合法的构造调用误报为 `reportCallIssue`。Typeshed 已删除这行，Pyright 也已将更新合入 `main`。[Pyright #11742](https://github.com/microsoft/pyright/issues/11742) · [Typeshed #15989](https://github.com/python/typeshed/pull/15989) · [Pyright #11727](https://github.com/microsoft/pyright/pull/11727)

2026-11-21，在本机 `.pist/tests/python315-locked/.venv` 的 `Lib/site-packages/pyright/dist/dist/typeshed-fallback/stdlib/builtins.pyi` 应用了同一处改动，只删除 `frozendict` 类里的 `def __init__(self) -> None: ...`。已验证字典位置参数和关键字参数两种写法均通过检查，且推断类型为 `frozendict[str, int]`。

原文件备份为 `.pist/tests/python315-locked/builtins.pyright-1.1.414.original.pyi`。需要撤销时，仅在仍使用 Pyright 1.1.414 的这套环境里用备份替换存根。重建环境会重新安装发布版存根，CI 也使用发布版存根。升级到包含该修复的正式版后，可直接使用新版本随附的存根。

## 背景与结论

原 TODO 要求 Python 3.15 正式发布后统一评估扫描结果快照的冻结模型与 tuple 容器。3.15.2 已发布，标准库提供内置 `frozendict`；与仅禁止字段赋值的 frozen 模型配合，可以表达嵌套只读快照，不必为普通映射自行实现冻结容器。`frozendict` 保留插入顺序、按映射内容比较，只有键和值均可哈希时才可哈希；冻结不等于每个扫描对象都需要作为哈希键。依据见 [Python 3.15 新特性](https://docs.python.org/3.15/whatsnew/3.15.html#pep-814-add-frozendict-built-in-type)和 [3.15.2 发布页](https://www.python.org/downloads/release/python-3152/)。

建议迁移扫描完成后发布的事实与 Catalog 结果，不冻结扫描器、覆盖整合及 Dialog 合并过程使用的临时状态。迁移主要解决共享快照可被调用方修改的问题；当前实验不支持将其描述为性能优化。tuple 与字段冻结本身不依赖 3.15，等待新版本主要是为了统一处理映射。公开容器类型与修改方式应一起调整，不把只有外层 frozen 的对象称为递归不可变快照。

## 实施范围

| 类型或阶段 | 迁移前 | 实施结果 |
| --- | --- | --- |
| `Dependency`、`ModMetadata`、Manifest | 模型已 frozen，依赖和 manifest 已是 tuple。 | 保留，避免重复迁移。 |
| `InstalledMod` | 字段可赋值，`map_files` 为 list，Dialog 外层为 dict、内层为 `CaseFoldDict`。 | 字段冻结，路径使用 tuple，Dialog 发布只读映射。通过 `DirMod`／`ZipMod` 的 `content_root()` 按需访问内容。 |
| Berries `ModScanReport` | mods、禁用文件名和禁用 metadata 名均为 list。 | 冻结报告字段，三组有序成员使用 tuple，保留物理包顺序与禁用名称排序。 |
| Pist `ModScanReport` | 继承公共报告，诊断使用 list。 | 扫描时用 list 收集诊断，返回时一次构造 tuple。 |
| Pist 展示排序 | 对公共报告中的 `mod.map_files` 原地排序。 | 仅在展示顺序需要改变时创建新包值，与原包共享只读 Dialog，保留物理包顺序与资源覆盖顺序。 |
| Campaign、Level、Map 和 Catalog | 已是 frozen dataclass，大部分成员已是 tuple，Catalog 的 Dialog 与包引用仍可变。 | 最终 Catalog 的 Dialog 已冻结，引用冻结后的 Mod 包。 |
| 中间加载、合并与覆盖解析 | 临时 list／dict 承担逐步累积、覆盖与查找。 | 保持可变，只在稳定结果发布边界冻结，不在循环中反复复制。 |
| 存档领域对象、规则编辑与 UI 状态 | 有明确的编辑职责。 | 不属于扫描快照迁移范围。 |

Dialog 在文件读取与合并阶段继续用 `CaseFoldDict`，发布时将外层语言映射转换为 `frozendict`，内层转换为以 `frozendict` 存储的 `FrozenCaseFoldDict`。后者保留 `casefold()` 查询和规范化键的迭代，空字符串保留为有效翻译。Pydantic 在 Mod 模型输入端接受普通映射和序列，JSON 清单仍输出对象与数组。Pydantic 下限同步提高到 2.14，依赖锁定版本仍为 2.14.4。

tuple 化只固定成员与顺序，不会冻结其中的对象。`ModScanReport.mods` 改 tuple 必须同时考虑 InstalledMod 的嵌套数据；同理，Catalog 中已有 tuple 不意味着整个 Catalog 已递归不可变。源码 docstring 应准确区分字段绑定冻结与完整快照只读。

内部数据类可用 `Mapping` 或 `Collection` 表达消费方所需的接口，接受调用方传入的可变容器，并按注解提供的操作访问。例如 `IndexDelta` 在预检和应用之间传递现有容器，`_MergedModContent` 将 Dialog 作为映射交给 Catalog。需要隔离输入后续修改时，在结果的发布边界构造独立快照。

## Python 与依赖验证

首轮评估中，本机 uv 从 0.13.5 更新到 0.13.7 后安装了 CPython 3.15.2。项目配置沿用当时的 Python 3.14，隔离环境 `.pist/tests/python315-env` 用于兼容性与原型实验。

使用 `UV_PROJECT_ENVIRONMENT=.pist/tests/python315-env` 与 `uv sync --all-packages --frozen --python 3.15.2` 尝试安装当前锁定依赖时失败：`pydantic-core==2.46.5` 进入 Rust 源码构建，本机缺少 Rust；构建后端自动准备 Rust 时又因其 HTTP 客户端缺少 SOCKS 代理支持而失败。这个结果表示当前机器无法直接复用锁文件安装，不等同于 Pydantic 永久不支持 Python 3.15。

单独在隔离环境安装二进制依赖后，Pydantic 2.14.2／pydantic-core 2.50.2 可以直接处理 `TypeAdapter(frozendict[str, str])` 的校验和 JSON 输出，无需额外自定义 schema。它们不是当前锁定版本，不能把这个原型结果当作锁定环境兼容性通过。aiohttp 3.14.5、lxml 6.1.3、gmpy2 2.3.2 也成功安装了 Windows 二进制包；这不是全部依赖的兼容性清单。

首轮评估时，PyYAML 6.0.3 缺少匹配 Windows CPython 3.15 的 wheel。源码构建又因缺少 Microsoft C++ Build Tools 失败，无法验证保持 C loader 的完整工作流。

2026-11-21，PyYAML 6.0.4 提供了 Windows CPython 3.15 x64 wheel，锁定的 Pydantic 和 aiohttp 相关依赖也已同步更新。提高最低版本前，分别在 Windows CPython 3.14.9 和 3.15.2 的全新隔离环境中用 `uv sync --all-packages --frozen --no-build` 成功安装，并确认存档 YAML 读取实际选择 `CSafeLoader`。项目将 PyYAML 单独指向上游 PyPI，以取得镜像尚未同步的 wheel。[PyYAML 6.0.4 发布文件](https://pypi.org/project/PyYAML/6.0.4/#files)

Pydantic 2.14 在模型字段收集后安装自己的初始化包装。Berries 在 Pydantic 完成类初始化后再装配字段策略，确保模型回调读取的是已校验的私有字段。迁移解释器时曾将 Pydantic 下限从 2.12 校正到原先锁定的 2.13.5，因为 2.12 缺少存档模型默认值依赖的参数。界面测试等待控件布局或后台加载完成，再发出点击或检查结果。

## 原型与测量

当前游戏使用 CeleMod 的 AIPlay 配置，默认仅扫描到两个已启用包，不能代表地图浏览的通常规模。因此用现有 Python 3.14 环境只读执行 `ModScanner.scan(include_disabled=True)` 捕获整个安装清单，不修改黑名单、游戏文件或本地数据库。样本有 306 个包、874 个地图路径和 45,718 条 Dialog，产生一个按既有错误回调处理的扫描错误；该样本不表示所有安装包都已完整解析。单次扫描约 2.66 秒，仅作为样本背景，不作前后性能对照。

在 Python 3.15.2／Pydantic 2.14.2 中，从同一个已加载 JSON 输入对比缩减模型。每个模型只保留 `filename`、`map_files` 和 `dialogs`；未模拟 manifest、ContentPath 校验、CaseFoldDict 查询、文件读取或 Catalog 整合。每种模型运行九次取中位数，内存使用另一次独立的 tracemalloc 测量，耗时不包含 tracemalloc。结果只说明这些容器表示的局部成本，不代表完整扫描、UI 启动或两代 Python 的性能差异。

| 缩减模型 | 构造中位数 | 构造后保留分配 | 峰值分配 |
| --- | ---: | ---: | ---: |
| 可变模型 + list + 嵌套 dict | 7.32 ms | 1,506,056 B | 1,522,480 B |
| 仅字段 frozen，仍为 list／dict | 9.41 ms | 1,506,056 B | 1,522,480 B |
| frozen + tuple，仍为嵌套 dict | 7.45 ms | 1,491,792 B | 1,508,784 B |
| frozen + tuple + 嵌套 frozendict | 7.88 ms | 1,496,136 B | 1,538,968 B |

同一原型重复执行时耗时有波动，未证明冻结带来稳定加速；tuple 和嵌套 frozendict 的保留分配差异也只有约 10–14 KiB，不足以支持显著内存优化结论。tracemalloc 数字不含共享输入的全部内存，不能解释为进程总内存或实际游戏安装清单大小。

原型另外验证了字段赋值被拒绝、内层映射确为 frozendict、映射写入被拒绝、插入顺序保留、映射按内容比较，以及四种模型的 JSON 编码后独立校验与按值相等。反例也已验证：仅字段 frozen 时仍可以向 `map_files` 追加成员。临时脚本为 `.pist/scripts/evaluate_scan_snapshot.py`，输入样本位于 `.pist/tests/scan-snapshot-input.json`；两者不属于产品包或公共协议。

## 迁移验收

回归覆盖 Dialog 忽略大小写查询、合并覆盖、空字符串和输入隔离，以及 Pist 展示排序不改变原报告。扫描清单 JSON 的对象和数组形状由导出测试验证。

2026-11-21 在 Windows 上使用 CPython 3.15.2 和同一锁定环境，对同一份真实安装只读执行全包扫描及随后用该报告构建 Catalog。共读取 302 个包、884 个地图路径和 52,921 条 Mod Dialog，其中 31 个包已启用，保留一条读取诊断。迁移前后各预热一次，交替执行各五轮取中位数。所有轮次的扫描清单 JSON、可见地图集及地图顺序和最终 Dialog 摘要一致。

| 阶段 | 迁移前 | 迁移后 |
| --- | ---: | ---: |
| 全包扫描 | 1705.01 ms | 1672.42 ms |
| 根据报告构建 Catalog | 71.78 ms | 72.76 ms |

这组数据只代表该安装样本，没有显示明显退化，也不足以得出稳定加速的结论。Pyright 使用前文记录的本地补丁验证，CI 的发布版存根仍会误报。

提高 Python 最低版本后，现有哨兵值改用 Python 3.15 内置的 `sentinel`。lazy import 与新 sampling profiler 可按实际调用场景或测量证据另行评估。
