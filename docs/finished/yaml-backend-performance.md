# YAML 读取开销与 Rust 后端测量

2026-11-08 对当前 PyYAML C 后端做了只读测量，并补充 YAMLRocks 的旁路微基准。当前工作流的开销已测得，但尚未实现满足现有 codec 契约的候选读取路径，因此没有测得替换后的性能收益。普通 Python 值的对照不能替代现有节点读取行为的对照；早期交付将其概括为 Rust 可加速 4–17 倍，超出了证据范围。没有更换项目依赖、读取实现或游戏文件。Python 升级与冻结模型的前序评估见 [Python 3.15 扫描快照评估](python315-scan-snapshots.md)。

## 环境与方法

环境为 Windows x86-64、CPython 3.14.9、PyYAML 6.0.3（`yaml.__with_libyaml__ == True`）、YAMLRocks 0.7.1。通过 `uv run --no-sync --all-packages --with yamlrocks` 临时加载候选包，没有修改 pyproject.toml 或 uv.lock；两个解析器在同一解释器运行，避免混入 Python 版本变化。

临时脚本为 `.pist/scripts/benchmark_yaml_backends.py` 和 `.pist/scripts/benchmark_yaml_nodes.py`，结果由脚本写到 `.pist/tests/yaml-backend-benchmark.json` 与 `.pist/tests/yaml-node-benchmark.json`。输入为当前真实 Mods 和 Saves，原文件仅读取；JSON 结果只含版本、文件名、计数、耗时与比较结果，不含存档内容。测试不访问腾讯表格或手工修改应用数据库。

工作流阶段计时在一次正常调用中包裹 `yaml.load`／`yaml.compose`，统计调用次数与墙钟耗时，包含文件读取的外层总耗时同时计入。它不是 CPU profile，也不以插桩结果推导细分函数的 CPU 比例。另行运行不包裹调用的工作流 benchmark，预热一次、五次取中位数；离线解析把同一输入预先读入内存，预热一次、九次取中位数，计时前执行 GC、结果在计时后释放，写出与补充实验五次取中位数。数据是本机热读取样本，不代表冷磁盘、其他机器或完整 UI 延迟。

## 当前实际开销

| 工作流 | 一次阶段测量的总耗时 | YAML 阶段 | 占该次总耗时 | 不插入阶段计时的总耗时中位数 |
| --- | ---: | ---: | ---: | ---: |
| 包含禁用包的 Mod 扫描 | 2,856.53 ms | 310 次 load，合计 66.39 ms | 2.3% | 3,361.14 ms |
| 存档 6 的浏览统计加载 | 1,041.25 ms | 1 次 compose，29.69 ms | 2.9% | 860.67 ms |

扫描范围显式包括禁用包，因为当前游戏使用 AIPlay 配置，已启用包很少。此次按既有错误回调继续处理了一个非致命扫描错误；没有把错误样本宣称为完整解析成功。310 份被读取的 manifest／metadata YAML 合计 132,709 UTF-8 字节。扫描的总耗时还包含文件与 ZIP 访问、Dialog 读取及模型构造；YAML 不是该样本的主要耗时。

浏览加载会读取主存档、可能存在的 Mod 备份及 CollabUtils2 数据，并建立统计投影；本次 YAML 阶段是 Collab 文件。Ender's Blender 在单独的初见数据入口按需读取，因此下表的 Blender 开销不能累加到当前浏览切换存档的耗时中。一次阶段测量与另外五次总耗时存在运行波动，不用不同批次的中位数作占比计算。

| 存档 | 字节数 | Mapping／Sequence／Scalar 节点数 | 当前 C compose | 当前完整领域读取 |
| --- | ---: | --- | ---: | ---: |
| CollabUtils2，槽位 2 | 40,592 | 未统计 | 1.04 ms | 1.38 ms |
| CollabUtils2，槽位 6 | 2,253,609 | 65／3／2,779 | 30.72 ms | 31.08 ms |
| Ender's Blender，槽位 6 | 846,351 | 2,270／368／79,493 | 499.75 ms | 665.14 ms |

节点统计按实际 Node 对象去重，避免别名把同一节点重复累计。Collab 文件大部分内容是嵌入 XML 的长标量，Session XML 仍按需解析；Blender 文件较小但节点数约为 Collab 的 29 倍。数据表明不能仅根据文件大小判断 YAML 读取成本，也不能把 Collab 的懒解析结论直接推广到 Blender。

## 旁路微基准：返回普通 Python 值

此组使用 PyYAML `CSafeLoader` 与 `yamlrocks.compat.safe_load()`，均产生普通 Python 值；每份真实输入都做了完整结果相等比较。它衡量解析、标量转换及 Python 结果构造的总成本，不是只比较底层语法扫描速度，也没有比较当前产品读取行为。样本最终值相等不足以证明接口等价：当前 codec 还观察标量原始文本、标签、重复映射成员及别名结构，这些信息可能已在普通值构造时丢失。

| 输入 | PyYAML C SafeLoader | YAMLRocks compat | 仅此微基准的耗时比 |
| --- | ---: | ---: | ---: |
| 310 份 manifest，合计约 133 KB | 42.36 ms | 6.33 ms | 6.7× |
| CollabUtils2，槽位 2 | 1.45 ms | 0.33 ms | 4.4× |
| CollabUtils2，槽位 6 | 33.76 ms | 6.00 ms | 5.6× |
| Ender's Blender，槽位 6 | 525.53 ms | 30.46 ms | 17.3× |

上述 manifest 和三个存档在 SafeLoader／compat 下的值均相等，但当前程序并不统一使用 SafeLoader 的值构造：manifest 使用保留标量字符串的 `CBaseLoader`，存档使用保留标量文本、标签及节点形状的 `compose()`。因此这些比值不能作为现有节点解析、领域读取或用户交互的替换加速比，不能据此估算能从 Blender 的 665 ms 中节省多少时间。

带结构信息的候选路径也做了测量：槽位 6 的 Collab 使用 YAMLRocks round-trip 解析约 11.94 ms，再生成 bulk tree 共约 17.95 ms；Blender 对应为 58.88 ms 和 152.77 ms。tree 是另一套数据结构，尚未计入与现有领域解码器适配的成本，也未证明具有当前 codec 所需的全部文本语义；这些数字同样不构成等价替换对照。

## 兼容性限制

当前 manifest 的 CBaseLoader 合计约 34.08 ms；YAMLRocks compat 的 310 份结果中有 19 份与它不同，不能用原样替换来获取该部分收益。已安装 0.7.1 的 `yamlrocks.compat.load()` 接受但忽略 Loader 参数，实际调用 safe_load，不实现 BaseLoader 的全字符串语义。

最小探针确认，未加引号的 `1.10`、`001`、`on`、日期和 `null` 在 CBaseLoader 下保持文本，而 compat 下分别成为 float、int、bool、date 和 None，连形似 null 的 key 也可能改变。先构造这些 Python 值再调用 str() 不能还原原始文本，例如小数末尾零和数字前导零已经丢失。

round-trip／bulk-tree 探针确认它能保留自定义标签、重复映射对和 alias 结构；但 tree 中这些标量的 value 已经是转换后的类型。后续应继续核对原始标量的获取方式、性能和 YAML 1.1 行为，不能因能保留文档格式就认定可以等价替换当前 Node codec。项目介绍和兼容层说明见 [YAMLRocks 仓库](https://github.com/frenck/YAMLRocks)；本次结果针对实际安装的 0.7.1，不把上游 benchmark 直接套用到 Pist。

## 写出补充测量

虽然本次关注读取，当前存档写出还有独立的成本：`YamlFile._dump()` 使用默认 Python emitter 的 `yaml.serialize()`，并未选择 C emitter。槽位 6 的 Collab 完整领域写出约 987.74 ms，Blender 约 854.99 ms。它们不是读取卡顿的组成部分。

同一预先构造的 Node 树，Python／C emitter 对 Collab 分别为 933.17／37.27 ms，对 Blender 分别为 879.16／235.77 ms。另一路普通 Python 值的序列化中，PyYAML CSafeDumper／YAMLRocks 对 Collab 为 40.96／8.64 ms，对 Blender 为 304.66／16.51 ms；后者没有包含领域模型转节点或转普通值的成本，不能与完整领域写出直接比较。

写出实现也不能仅按计时切换：Collab 原始 Node 树经 Python 和 C emitter 写出、再读回后，都出现部分嵌入 XML 字符串的空白变化。C emitter 样本中有 29 个 XML 字符串发生变化，逐元素核对未发现标签、属性或 strip 后元素文本的差异；这只验证了该样本，既不要求 YAML 词法保真，也没有证明任意嵌入载荷都能这样处理。Blender 的 C emitter 样本按加载值往返相等。若调整写出，仍须按现有存档 codec 和游戏协议回归，不能把原生 emitter 的快路径作为本次已验证的生产变更。

## 结论与后续验证重点

当前可确认的是 Blender 的 YAML 节点构建约半秒、完整领域读取约 665 ms，是值得优化的实际开销；普通扫描与 Collab 浏览加载中 YAML 只占几个百分点。旁路微基准表明 YAMLRocks 在普通值构造任务上更快，但尚不能回答它在满足现有读取契约后是否更快、快多少。后端替换的性能结论保持未验证。

下一步应优先解决原始标量与标签的适配，选择直接面向候选 tree 的领域解码，或评估其他能提供相应能力的后端；测量时计入整套适配和领域模型构造。使用相同存档分别比较领域值、失败行为、别名／重复键处理及写出后的独立读取，再测整体耗时。当前没有修改生产代码，不需要为本次只读实验运行全量产品测试。
