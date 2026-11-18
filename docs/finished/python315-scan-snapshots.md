# Python 3.15 扫描快照评估

2026-11-05 完成第一轮评估与隔离实验。本文记录当前模型、迁移范围和验证结果；生产模型尚未迁移，项目仍支持 Python 3.14，后续实施见 [TODO](../TODO.md)。

## 背景与结论

原 TODO 要求 Python 3.15 正式发布后统一评估扫描结果快照的冻结模型与 tuple 容器。3.15.2 已发布，标准库提供内置 `frozendict`；与仅禁止字段赋值的 frozen 模型配合，可以表达嵌套只读快照，不必为普通映射自行实现冻结容器。`frozendict` 保留插入顺序、按映射内容比较，只有键和值均可哈希时才可哈希；冻结不等于每个扫描对象都需要作为哈希键。依据见 [Python 3.15 新特性](https://docs.python.org/3.15/whatsnew/3.15.html#pep-814-add-frozendict-built-in-type)和 [3.15.2 发布页](https://www.python.org/downloads/release/python-3152/)。

建议迁移扫描完成后发布的事实与 Catalog 结果，不冻结扫描器、覆盖整合及 Dialog 合并过程使用的临时状态。迁移主要解决共享快照可被调用方修改的问题；当前实验不支持将其描述为性能优化。tuple 与字段冻结本身不依赖 3.15，等待新版本主要是为了统一处理映射。公开容器类型与修改方式应一起调整，不把只有外层 frozen 的对象称为递归不可变快照。

## 当前状态与具体范围

| 类型或阶段 | 当前状态 | 建议处理 |
| --- | --- | --- |
| `Dependency`、`ModMetadata`、Manifest | 模型已 frozen，依赖和 manifest 已是 tuple。 | 保留，避免重复迁移。 |
| `InstalledMod` | 字段可赋值，`map_files` 为 list，Dialog 外层为 dict、内层为 `CaseFoldDict`。 | 冻结字段绑定，路径改 tuple，发布只读的嵌套 Dialog 映射；继续通过 `DirMod`／`ZipMod.open()` 按需打开资源。 |
| Berries `ModScanReport` | mods、禁用文件名和禁用 metadata 名均为 list。 | 冻结报告字段，三组有序成员改 tuple；保留物理包顺序与禁用名称排序。 |
| Pist `ModScanReport` | 继承公共报告，诊断使用 list。 | 诊断改 tuple；扫描器仍用 list 收集，返回时一次构造快照。 |
| Pist 展示排序 | 原地调用 `mod.map_files.sort()`，修改了公共扫描器返回的包。 | 根据排序结果创建应用报告中的新包值，不修改输入包；包顺序和资源覆盖顺序保持不变。 |
| Campaign、Level、Map 和 Catalog | 已是 frozen dataclass，大部分成员已是 tuple；Catalog 的 Dialog 与包引用仍可变。 | 不重复修改已有 tuple；冻结包与最终 Dialog 后再确认完整结果的共享边界。 |
| 中间加载、合并与覆盖解析 | 临时 list／dict 承担逐步累积、覆盖与查找。 | 保持可变，只在稳定结果发布边界冻结，不在循环中反复复制。 |
| 存档领域对象、规则编辑与 UI 状态 | 有明确的编辑职责。 | 不属于扫描快照迁移范围。 |

Dialog 需要保留 `CaseFoldDict` 现有的查找、键归一化和后写覆盖行为。普通 `frozendict` 没有忽略大小写查询语义，不能直接替换内层类型。实施时应评估一个只读 Mapping 形式的 `FrozenCaseFoldDict`，以 `frozendict` 保存规范化后的成员；不要把可变的 CaseFoldDict 包在冻结外层就认为已完成。文件读取与合并入口可以继续返回可变工作结果，在 InstalledMod／Catalog 的发布边界转换。具体类型、序列化适配和消费方注解应同批修改并验证。

tuple 化只固定成员与顺序，不会冻结其中的对象。`ModScanReport.mods` 改 tuple 必须同时考虑 InstalledMod 的嵌套数据；同理，Catalog 中已有 tuple 不意味着整个 Catalog 已递归不可变。源码 docstring 应准确区分字段绑定冻结与完整快照只读。

## Python 与依赖验证

本机 uv 从 0.13.5 更新到 0.13.7 后安装了 CPython 3.15.2。项目 `.venv`、`.python-version`、锁文件、最低 Python 版本和 CI 未修改。隔离环境位于 `.pist/tests/python315-env`，仅用于本次兼容性与原型实验。

使用 `UV_PROJECT_ENVIRONMENT=.pist/tests/python315-env` 与 `uv sync --all-packages --frozen --python 3.15.2` 尝试安装当前锁定依赖时失败：`pydantic-core==2.46.5` 进入 Rust 源码构建，本机缺少 Rust；构建后端自动准备 Rust 时又因其 HTTP 客户端缺少 SOCKS 代理支持而失败。这个结果表示当前机器无法直接复用锁文件安装，不等同于 Pydantic 永久不支持 Python 3.15。

单独在隔离环境安装二进制依赖后，Pydantic 2.14.2／pydantic-core 2.50.2 可以直接处理 `TypeAdapter(frozendict[str, str])` 的校验和 JSON 输出，无需额外自定义 schema。它们不是当前锁定版本，不能把这个原型结果当作锁定环境兼容性通过。aiohttp 3.14.5、lxml 6.1.3、gmpy2 2.3.2 也成功安装了 Windows 二进制包；这不是全部依赖的兼容性清单。

PyYAML 6.0.3 在本次索引查询中没有匹配 Windows CPython 3.15 的 wheel；允许源码构建后又因缺少 Microsoft C++ Build Tools 失败。当前环境尚不能进行完整 Berries／Pist 的 3.15 回归。项目已有优先选择 C YAML loader 的性能要求，不以复制旧解释器的扩展模块或强制退回纯 Python loader 作为升级完成。下一步需确认正式 wheel 或可重复的 C 扩展构建，再使用 uv 更新必要依赖与锁文件、运行完整验证，最后决定是否提升最低 Python 版本。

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

## 实施顺序与验收

1. 准备可以保留 C YAML 路径的 3.15 隔离环境，核验必要的依赖升级；避免把更换解释器、批量升级所有依赖与冻结模型混为一次无法归因的性能对照。
2. 明确只读 Dialog 映射的最小查询契约与 Pydantic 转换／序列化边界；覆盖忽略大小写查找、重复键覆盖、输入别名隔离及 JSON 形状。
3. 同步迁移 InstalledMod、两层报告和 Catalog 的最终容器；Pist 排序使用新值，保留包发现、延迟依赖加载和地图覆盖顺序；扫描器的内部构建过程保持可变。
4. 补充输入容器后续修改不能影响快照、应用排序不修改公共输入，以及重复扫描不共享可变诊断的回归；JSON 数组与对象形状继续满足当前导出协议。
5. 运行扫描、Dialog、Catalog、浏览与导出的相关测试及静态检查，阶段集成时再做完整测试；用同一安装范围的前后 benchmark 检查扫描与浏览加载成本，不以原型毫秒数替代验收。

内置 sentinel、lazy import 与新 sampling profiler 是 Python 3.15 的其他能力，不属于原冻结快照 TODO；需要实际调用场景或测量证据再分别推进，不在本次评估中顺带更换。
