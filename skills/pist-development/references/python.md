# Python 约定

适用于 Berries、Pist、测试和示例。自动检查规则见[工具配置](../../../pyproject.toml)和[导入约定](../../../docs/testing.md#导入约定)。

## 命名

- 模块与包名按职责选择单复数。集合、规则或记录用复数，单一模型、协议或过程用单数，不为形式统一而改名。
- 迭代索引用 `i`、`j`、`k`，未用索引用 `_`。元素和有业务含义的编号使用语义名称。
- 按[缩写表](../../../tests/check_names.py)逐词判断。`PREFERRED_ABBREVIATIONS` 中的词在各种命名中统一缩写。`URL`、`XML`、`API` 等作为独立术语保留。
- 对需要区分场景的词，局部变量优先缩写。函数、类、字段和参数用单个单词命名时写全称，多个单词时考虑缩写，如 `directory` 和 `game_dir`。
- 缩写会遮蔽内置名称或引起歧义时保留全称。例如局部变量 `directory` 不缩写为 `dir`，同一作用域内的 `request` 和 `requirement` 不能都缩写为 `req`。
- 只有同时存在孤立输入的候选结果和全局整合后的最终结果时，才给候选结果加 `local_` 前缀。最终结果不加前缀。`local_` 表示尚未整合加载、覆盖或组合关系，与宿主文件系统无关。
- Manifest 声明、扫描路径、`ModSnapshot.map_files`、依赖列表等直接输入事实不加 `local_`。按声明或结果语义选用 `required`、`optional`、`loaded`、`resolved`、`satisfied` 等限定词。

## 模块与导入

- 包的 `__init__.py` 只提供稳定公共入口，实现放在职责明确的子模块。包内优先从实现所属模块导入，包外使用公开入口。
- 仅用于类型注解或类型别名、运行时也可导入的名称，优先在模块顶层使用 `lazy import` 或 `lazy from ... import ...`，让运行时也能解析类型。只有类型存根提供的名称和仅供静态检查的声明保留在 `if TYPE_CHECKING:` 中。涉及循环依赖时，验证模块初始化和首次解析注解都能成功。
- `berries.types` 集中定义 `StrPath` 等跨领域的简单类型别名，`berries.pydantic_types` 存放共享的 Pydantic 校验类型。领域专用别名和模型留在拥有相应协议、配置或持久化语义的模块。

## 类型与表达式

- Pydantic 模型优先用类参数声明配置，如 `class Settings(BaseModel, frozen=True, extra='forbid')`。默认忽略额外字段时省略 `extra`。同一基类需要同时派生冻结和可变模型时，参照 `XmlModel` 在基类显式指定 `metaclass=type(BaseModel)`，各级冻结子类均声明 `frozen=True`，让 Pyright 识别只读字段。
- 外部输入在协议边界用 Pydantic 校验。内部保持精确类型，避免无必要的 `Any` 或 `object`。注解描述调用方实际需要或保证的能力。例如只要求可挂载时使用 `Widget`，需要区分具体类型时再声明具体类型，避免枚举偶然的实现分支。
- 需要显式类型时标注变量或属性。内置空容器用 `values: list[T] = []`、`groups: dict[K, V] = {}`、`items: tuple[T, ...] = ()`。没有字面量时用普通构造器，如 `seen: set[T] = set()`、`members: KeyedDict[K, T] = KeyedDict(key=...)`。
- 不为静态提示写 `list[T]()` 或 `dict[K, V]()`。非空初始化能可靠推导时省略冗余注解，已声明属性后续赋值不重复标注。确实消费运行时类型参数的模型和自定义类型保留类型实参。
- 副作用调用直接写成语句。纯校验和解析遵守[边界、数据与错误](design.md#边界数据与错误)，仅需校验时可用 `_ =` 显式丢弃框架返回的转换结果。

## 数据类与可变性

- Python 类的可变性只按公开接口和公开字段判断。不可变类型可以使用可变的私有字段，检查调用方能否通过公开接口、返回值或持有的引用改变可观察状态，无需逐层冻结内部容器。
- `@dataclass(frozen=True)` 与手写 `object.__setattr__()` 的组合属于反模式，构造和 `__post_init__` 阶段也禁止这样绕过冻结。可在构造前准备好字段值，或用普通类和只读属性。
- 数据类只查询映射时用 `Mapping[K, V]` 声明字段，接受调用方提供的可变映射，仅使用注解提供的接口。空默认值可直接写成 `frozendict()`，需要隔离后续修改的快照在发布边界冻结，实际会写入的容器使用独立的可变默认值。

## Pyright 与 sentinel

Python 3.15 内置的 `sentinel` 可用于递归类型别名。Pyright 1.1.414 对未标注的容器字面量会重新展开值类型，回写时可能将同一哨兵误报为不兼容。优先给目标容器加显式注解。

```python
from collections.abc import Mapping

UNKNOWN = sentinel('UNKNOWN')
type Value = int | Mapping[str, Value] | UNKNOWN


def inferred(values: dict[str, Value], key: str) -> None:
    x = {key: values[key]}
    values[key] = x[key]  # Pyright 1.1.414 报 UNKNOWN 与自身不兼容


def annotated(values: dict[str, Value], key: str) -> None:
    x: dict[str, Value] = {key: values[key]}
    values[key] = x[key]
```

仅在类型注解无法表达真实类型时，才在边界处使用最小范围的 `cast`。公开接口的类型回归见[静态类型回归](../../../docs/testing.md#静态类型回归)。
