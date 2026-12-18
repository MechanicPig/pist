"""Present Mod CLI results without performing scans, planning or file writes."""

import sys
from collections.abc import Iterable, Mapping

from berries.game.everest import DEFAULT_VERSION

from .constraints import ModRequirement, ResolutionCycle
from .dependencies import DepImpact
from .diagnostics import DepIssue, DuplicateName, IncompatibleDep, ModIssue
from .graph import DepDeclaration, DepGraph
from .inspection import DepStatus
from .management import ModManager
from .plans import ModCheck, ModDisablePlan, ModPlan, ModSelection
from .resolution import ResolutionIssue, ResolutionLimit

_REASONS = {
    'missing': '未安装',
    'disabled': '已禁用',
    'version': '版本不兼容',
    'blocked': '依赖未能加载',
    'cycle': '必需依赖循环',
    'duplicate': '同名模块重复启用',
}


def show_inventory(manager: ModManager) -> None:
    selection = manager.selection
    for state, filenames in (('启用', selection.enabled), ('禁用', selection.disabled)):
        for filename in filenames:
            modules = ', '.join(
                f'{m.name} {m.version or DEFAULT_VERSION}' for m in manager.mods[filename].manifest
            )
            print(f'{state} {filename} {modules or "（空清单）"}')


def show_gaps(gaps: Mapping[str, tuple[DepStatus, ...]]) -> None:
    for name, entries in gaps.items():
        providers = entries[0].providers
        if providers:
            installed = ', '.join(
                f'{p.filename} {p.metadata.version or DEFAULT_VERSION}' for p in providers
            )
            print(f'[version] {name} 无兼容版本，已安装 {installed}')
        else:
            print(f'[missing] {name} 未安装')
        for item in entries:
            kind = '可选' if item.optional else '必需'
            print(
                f'  {item.source.filename} {item.source.name} → {item.dependency.version or DEFAULT_VERSION}（{kind}）'
            )
    print(f'共 {len(gaps)} 个依赖缺口')


def show_declarations(declarations: Iterable[DepDeclaration]) -> None:
    for item in declarations:
        kind = '可选' if item.optional else '必需'
        version = '' if item.dep.version is None else f' {item.dep.version}'
        print(f'{item.mod.filename} {item.metadata.name} → {item.dep.name}{version}（{kind}）')


def _describe(issue: ModIssue, selection: ModSelection) -> str:
    message = f'[{issue.kind}] {_REASONS[issue.kind]} {issue.filename} {issue.name}'
    if isinstance(issue, DepIssue):
        dep = issue.dependency
        kind = '可选' if issue.optional else '必需'
        message += f' → {dep.name} {dep.version or DEFAULT_VERSION}（{kind}）'
    selected = None
    if isinstance(issue, (IncompatibleDep, DuplicateName)):
        selected = issue.selected
        if issue.builtin_version is not None:
            message += f' 引擎版本 {issue.builtin_version}'
    for provider in issue.providers:
        state = '启用' if provider.filename in selection.enabled_set else '禁用'
        if provider == selected:
            state = '已加载'
        message += f' {provider.filename} {provider.metadata.version or DEFAULT_VERSION}（{state}）'
    return message


def show_files(label: str, filenames: tuple[str, ...]) -> None:
    for filename in filenames:
        print(f'{label} {filename}')


def show_impact(impact: DepImpact, label: str) -> None:
    show_files('受影响', impact.affected)
    show_files(label, impact.orphaned)


def _describe_cycle(cycle: ResolutionCycle) -> str:
    names = [p.name for p in cycle.providers]
    names.append(names[0])
    return '必需依赖循环 ' + ' → '.join(names)


def _describe_requirement(req: ModRequirement, graph: DepGraph | None) -> str:
    if req.excluded:
        via = f'（name:{req.name}）' if req.name is not None else ''
        return f'指定禁用 {req.filename}{via}'
    if req.fixed:
        return f'已固定启用 {req.filename}'
    if req.dependency is not None:
        dependency = f'{req.dependency.name} {req.dependency.version or DEFAULT_VERSION}'
        if req.source is None:
            return f'请求启用 {dependency}'
        kind = '可选' if req.optional else '必需'
        return f'{req.source.filename} {req.source.name} → {dependency}（{kind}）'
    if req.source is not None:
        return f'{req.source.filename} 声明了内置模块 {req.source.name}'
    if req.filename is not None:
        return f'请求启用 file:{req.filename}'
    if graph is not None and req.name is not None:
        files = dict.fromkeys(p.filename for p in graph.providers(req.name))
        if len(files) > 1:
            return f'请求启用 {req.name}（候选 {", ".join(files)}）'
    return f'请求启用 {req.name}'


def _describe_resolution(issue: ResolutionIssue, graph: DepGraph | None) -> str:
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
    details.extend(rule.message for rule in issue.rules)
    details.extend(_describe_cycle(cycle) for cycle in issue.cycles)
    return '[conflict] 以下条件无法同时满足\n  ' + '\n  '.join(details)


def show_check(check: ModCheck) -> None:
    for issue in check.issues:
        print(_describe(issue, check.selection), file=sys.stderr)
    selection = check.selection
    print(
        f'启用 {len(selection.enabled)} 个包，禁用 {len(selection.disabled)} 个包，'
        f'{len(check.issues)} 项加载问题'
    )


def show_plan(plan: ModPlan | ModDisablePlan, *, graph: DepGraph | None = None) -> None:
    if isinstance(plan, ModPlan) and plan.resolution_issues:
        for conflict in plan.resolution_issues:
            print(_describe_resolution(conflict, graph), file=sys.stderr)
        print('求解失败，以下仅为诊断预览', file=sys.stderr)
    show_files('启用', plan.changes.to_enable)
    show_files('禁用', plan.changes.to_disable)
    if isinstance(plan, ModDisablePlan):
        show_impact(plan.impact, '可禁用依赖')
    show_check(plan.check)
