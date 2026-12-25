"""加载结果与诊断子类草案。已实现的声明查询见 berries.game.mods.dependencies.DepGraph。"""

from collections.abc import Mapping
from dataclasses import dataclass

from berries.game.mods.dependencies import DepDecl
from berries.game.mods.manifest import ModuleMeta
from berries.game.mods.scanner import ModSnapshot
from berries.game.version import Version

@dataclass(frozen=True, slots=True)
class DepIssue:
    """某条声明在静态解析中的不满足事实，通过具体子类区分。"""

    declaration: DepDecl

@dataclass(frozen=True, slots=True)
class MissingDep(DepIssue):
    """没有已安装的同名候选，也没有对应的引擎身份。"""

@dataclass(frozen=True, slots=True)
class DisabledDep(DepIssue):
    """没有已加载或已启用的兼容提供者，但禁用的 Mod 中有兼容候选。

    candidates 保留全部同名安装候选，不仅包含兼容的禁用候选。
    已加载同名身份版本不兼容时，优先报告 IncompatibleDep。
    """

    candidates: tuple[tuple[ModSnapshot, ModuleMeta], ...]

@dataclass(frozen=True, slots=True)
class IncompatibleDep(DepIssue):
    """已加载同名身份不兼容，或所有安装候选均不兼容。

    candidates 保留全部同名安装候选；selected 是静态解析中已加载的
    提供者，不是预先选择的最高版本。引擎身份用 builtin_version 表达，
    此时 selected 为 None；没有已加载身份时两者均为 None。
    """

    candidates: tuple[tuple[ModSnapshot, ModuleMeta], ...]
    selected: tuple[ModSnapshot, ModuleMeta] | None
    builtin_version: Version | None

@dataclass(frozen=True, slots=True)
class UnloadedDep(DepIssue):
    """存在已启用的兼容候选，但在本次静态解析中没有加载。

    candidates 保留全部同名安装候选。候选自身的依赖或同名竞争原因
    通过 LoadResult.issues 查询，不递归嵌入问题对象，也不推断 DLL 失败。
    """

    candidates: tuple[tuple[ModSnapshot, ModuleMeta], ...]

@dataclass(frozen=True, slots=True)
class LoadIssue:
    """某个已启用的 Mod 中未加载的条目，各具体问题通过子类表达。

    禁用的 Mod 不视为加载问题；该条目未加载不代表 Mod 内其他条目或资源
    也未加载。调用方按具体子类处理，不依赖原因枚举。
    """

    mod: ModSnapshot
    metadata: ModuleMeta

@dataclass(frozen=True, slots=True)
class UnsatisfiedDeps(LoadIssue):
    """依赖条件未满足，deps 保留具体未满足的声明且不能为空。"""

    deps: tuple[DepIssue, ...]

@dataclass(frozen=True, slots=True)
class DuplicateName(LoadIssue):
    """加载器因同名身份已加载而跳过该条目。

    loaded_mod 为 None 时，loaded_metadata 表达引擎身份，不伪造 Mod。
    延迟项尚未通过依赖检查时仍报告 UnsatisfiedDeps，不仅根据最终
    存在同名身份就将它改判为重复项。
    """

    loaded_metadata: ModuleMeta
    loaded_mod: ModSnapshot | None

@dataclass(frozen=True, slots=True)
class LoadResult:
    """一次静态加载解析，假定通过依赖检查的模块能够正常加载。

    loaded 表达最终加载的 metadata 到所属 Mod 的归属关系，不承诺映射
    迭代顺序为加载顺序；content_order 单独保留 Mod 首次内容加载顺序。
    disabled_mods 记录未启用的 Mod。其他未加载条目统一进入 issues，
    同名但来自不同 Mod 的问题分别保留，不用单值映射合并。

    metadata 按值相等；成功加载的身份名称唯一，使用单值映射不会
    丢失成功项。映射值仍是 ModSnapshot，不承诺 Mod 对象递归不可变。
    引擎身份仅参与依赖满足和同名判定，不进入 loaded 或 content_order。
    不执行 DLL，也不建模 DLL 失败后资源已扫描等运行时状态。
    """

    loaded: Mapping[ModuleMeta, ModSnapshot]
    content_order: tuple[ModSnapshot, ...]
    disabled_mods: tuple[ModSnapshot, ...]
    issues: tuple[LoadIssue, ...]
