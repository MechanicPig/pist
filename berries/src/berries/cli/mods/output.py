"""Present Mod CLI results without performing scans, planning or file writes."""

import sys
lazy from collections.abc import Iterable, Mapping, Sequence

from berries.cli.output import show_rows
from berries.game.mods import dependencies as deps
from berries.game.mods.management import ModAddition, ModDisablePlan, ModRemoval, ModResolvePlan
from berries.game.mods.manifest import DEFAULT_VERSION
from berries.game.mods.resolution import ResolutionLimit
lazy from berries.game.mods.inventory import ModInventory
lazy from berries.game.mods.management import DepStatus, ModCheck, ModPlan
lazy from berries.game.mods.manifest import ModuleSpec
lazy from berries.game.mods.resolution import ModRequirement, ResolutionCycle, ResolutionIssue
lazy from berries.game.mods.selection import ModSelection
lazy from berries.game.version import Version

from . import inspection

_REASONS = {
    'missing': '未安装',
    'disabled': '已禁用',
    'version': '版本不兼容',
    'blocked': '依赖未能加载',
    'cycle': '必需依赖循环',
    'duplicate': '同名模块重复启用',
}


def _version_text(version: Version | None) -> str:
    return (version or DEFAULT_VERSION).text


def show_inventory(inventory: ModInventory, *, as_json: bool) -> None:
    disabled = set(inventory.disabled_filenames)
    if as_json:
        show_rows(
            (inspection.mod(mod, enabled=mod.filename not in disabled) for mod in inventory.mods),
            as_json=True,
        )
        return
    for mod in sorted(inventory.mods, key=lambda m: m.filename in disabled):
        state = '禁用' if mod.filename in disabled else '启用'
        modules = ', '.join(f'{m.name} {_version_text(m.version)}' for m in mod.manifest)
        print(f'{state} {mod.filename} {modules or "（空清单）"}')


def show_gaps(gaps: Mapping[str, Sequence[DepStatus]]) -> None:
    for name, entries in gaps.items():
        providers = entries[0].providers
        if providers:
            installed = ', '.join(
                f'{p.filename} {_version_text(p.metadata.version)}' for p in providers
            )
            print(f'[version] {name} 无兼容版本，已安装 {installed}')
        else:
            print(f'[missing] {name} 未安装')
        for item in entries:
            kind = '可选' if item.optional else '必需'
            print(
                f'  {item.source.filename} {item.source.name} → {_version_text(item.spec.version)}（{kind}）'
            )
    print(f'共 {len(gaps)} 个依赖缺口')


def show_declarations(declarations: Iterable[deps.DepDecl], *, as_json: bool) -> None:
    if as_json:
        show_rows(
            (
                {
                    'source': inspection.provider(item.provider),
                    'spec': item.spec.model_dump(mode='json'),
                    'optional': item.optional,
                }
                for item in declarations
            ),
            as_json=True,
        )
        return
    for item in declarations:
        kind = '可选' if item.optional else '必需'
        version = '' if item.spec.version is None else f' {item.spec.version.text}'
        print(
            f'{item.provider.filename} {item.metadata.name} → {item.spec.name}{version}（{kind}）'
        )


def _describe(issue: deps.ModIssue, selection: ModSelection) -> str:
    message = f'[{issue.kind}] {_REASONS[issue.kind]} {issue.filename} {issue.name}'
    if isinstance(issue, deps.DepIssue):
        spec = issue.spec
        kind = '可选' if issue.optional else '必需'
        message += f' → {spec.name} {_version_text(spec.version)}（{kind}）'
    selected = None
    if isinstance(issue, (deps.IncompatibleDep, deps.DuplicateName)):
        selected = issue.selected
        if issue.builtin_version is not None:
            message += f' 引擎版本 {issue.builtin_version.text}'
    for provider in issue.providers:
        state = '启用' if provider.filename in selection.enabled_set else '禁用'
        if provider == selected:
            state = '已加载'
        message += f' {provider.filename} {_version_text(provider.metadata.version)}（{state}）'
    return message


def show_files(label: str, filenames: Iterable[str]) -> None:
    for filename in filenames:
        print(f'{label} {filename}')


def show_impact(impact: deps.DepImpact, label: str) -> None:
    show_files('受影响', impact.affected)
    show_files(label, impact.orphaned)


def _describe_cycle(cycle: ResolutionCycle) -> str:
    names = [p.name for p in cycle.providers]
    names.append(names[0])
    return '必需依赖循环 ' + ' → '.join(names)


def _describe_target(target: str | ModuleSpec) -> str:
    if isinstance(target, str):
        return target
    return f'{target.name} {_version_text(target.version)}'


def _describe_requirement(req: ModRequirement, graph: deps.DepGraph) -> str:
    if req.excluded:
        return f'指定禁用 {req.filename}'
    if req.fixed:
        return f'已固定启用 {req.filename}'
    if req.spec is not None:
        dependency = _describe_target(req.spec)
        if req.source is None:
            return f'请求启用 {dependency}'
        kind = '可选' if req.optional else '必需'
        return f'{req.source.filename} {req.source.name} → {dependency}（{kind}）'
    if req.source is not None:
        return f'{req.source.filename} 声明了内置模块 {req.source.name}'
    if req.filename is not None:
        return f'请求启用文件 {req.filename}'
    assert req.name is not None
    files = dict.fromkeys(p.filename for p in graph.providers(req.name))
    if len(files) > 1:
        return f'请求启用 {req.name}（候选 {", ".join(files)}）'
    return f'请求启用 {req.name}'


def _describe_rule(rule: deps.ModConflictRule) -> str:
    return ' 与 '.join(sorted(map(_describe_target, rule.members))) + ' 同时启用'


def show_conflict_warning(rule: deps.ModConflictRule) -> None:
    print(f'警告 {_describe_rule(rule)}', file=sys.stderr)


def _describe_resolution(issue: ResolutionIssue, graph: deps.DepGraph) -> str:
    if isinstance(issue, ResolutionLimit):
        return (
            f'[limit] 已达到 {issue.rounds} 轮求解上限，尚未确定是否有解。'
            '可调高 --max-cycle-rounds 后重试。'
        )
    details = [_describe_requirement(req, graph) for req in issue.requirements]
    details.extend(
        f'{pair.left.filename} 与 {pair.right.filename} 均提供 {pair.name}'
        for pair in issue.duplicates
    )
    details.extend(_describe_rule(rule) for rule in issue.rules)
    details.extend(_describe_cycle(cycle) for cycle in issue.cycles)
    return '[conflict] 以下条件无法同时满足\n  ' + '\n  '.join(details)


def show_check(check: ModCheck) -> None:
    for issue in check.issues:
        print(_describe(issue, check.selection), file=sys.stderr)
    selection = check.selection
    print(
        f'启用 {len(selection.enabled)} 个 Mod，禁用 {len(selection.disabled)} 个 Mod，'
        f'{len(check.issues)} 项加载问题'
    )


def show_plan(plan: ModPlan) -> None:
    if isinstance(plan, ModAddition):
        show_files('拟添加', plan.added)
    elif isinstance(plan, ModRemoval):
        show_files('拟移除', plan.removed)
    if isinstance(plan, ModResolvePlan) and plan.resolution_issues:
        for conflict in plan.resolution_issues:
            print(_describe_resolution(conflict, plan.graph), file=sys.stderr)
        print('求解失败，以下仅为诊断预览', file=sys.stderr)
    show_files('启用', plan.changes.to_enable)
    show_files('禁用', plan.changes.to_disable)
    if isinstance(plan, ModDisablePlan):
        show_impact(plan.impact, '可移除依赖' if isinstance(plan, ModRemoval) else '可禁用依赖')
    show_check(plan)
