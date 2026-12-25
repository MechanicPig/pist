"""CLI presentation and explicit write boundary for Mod management."""

import sys
from dataclasses import dataclass
from itertools import chain
lazy from collections.abc import Iterable
lazy from pathlib import Path
lazy from typing import Annotated

from cyclopts import App, Group, validators
lazy from cyclopts import ArgumentCollection, Parameter

from berries.cli.config import defaults
from berries.cli.output import show_rows
from berries.game.mods.dependencies import BuiltinVersions, DepGraph
from berries.game.mods.lists import BLACKLIST_FILENAME, encode_list, render_list, update_list
from berries.game.mods.management import ModManager
from berries.game.mods.paths import mods_dir
from berries.game.mods.scanner import ModScanner, ModScanStage
from berries.utils import format_error
lazy from berries.cli.arguments import GameDir, JsonOutput, MaxRounds
lazy from berries.game.mods.inventory import ModInfo, ModInventory, Provider
lazy from berries.game.mods.management import ModDisablePlan, ModEnablePlan, ModScope
lazy from berries.game.mods.scanner import ModScanError
lazy from berries.game.mods.selection import ModSelection
lazy from berries.game.version import Version

from . import inspection, output
lazy from .arguments import Conflicts, Excluded, Filename, QueryTargets

app = App(name='mods', version_flags=())
_TARGET_USAGE = '(-n NAME | -f FILE)... [OPTIONS]'
_RESOLVE_TARGETS = Group('求解目标', validator=validators.LimitedChoice(min=1, max=2))

type _Filenames = Annotated[list[str], Parameter(help='Mods 下的 ZIP 文件名或目录名，区分大小写')]
type _SkipUnreadable = Annotated[
    bool, Parameter(help='跳过读取失败的 Mod 并警告，清单格式错误仍使用 dummy 元数据')
]
type _Recursive = Annotated[bool, Parameter(alias='-r')]
type _Traverse = Annotated[_Recursive, Parameter(help='递归展开依赖声明')]
type _ShowOptional = Annotated[bool, Parameter(help='包含可选依赖')]
type _RequireOptional = Annotated[bool, Parameter(help='一并要求已安装且版本兼容的可选依赖')]
type _Apply = Annotated[bool, Parameter(help='只把本次开关变化写入 Mods/blacklist.txt，保留注释')]
type _AllowIssues = Annotated[bool, Parameter(help='允许带加载问题写入，求解失败仍不写入')]

# An explicit version must parse even when its text is "none" or "null".
type _Version = Annotated[
    Version | None, Parameter(converter=lambda _, tokens: Version(tokens[0].value))
]


def _export(
    selection: ModSelection,
    blacklist: Path | None,
    whitelist: Path | None,
    skipped: Iterable[str],
) -> None:
    if (
        blacklist is not None
        and whitelist is not None
        and blacklist.resolve() == whitelist.resolve()
    ):
        raise ValueError('黑名单和白名单需要不同的输出文件')
    outputs = [
        (label, path, render_list(files))
        for label, path, files in (
            # Skipped mods are still physically present in Everest's Mods directory.
            ('blacklist', blacklist, chain(selection.disabled, skipped)),
            ('whitelist', whitelist, selection.enabled),
        )
        if path is not None or (blacklist is None and whitelist is None)
    ]
    for _, path, _ in outputs:
        if path is not None:
            if path.exists():
                raise FileExistsError(f'文件已存在，未覆盖 {path}')
            if not path.parent.is_dir():
                raise FileNotFoundError(f'输出目录不存在 {path.parent}')
    for label, path, text in outputs:
        if path is None:
            print(f'[{label}]\n{text}', end='')
        else:
            with path.open('xb') as file:
                file.write(encode_list(text))
            print(f'已写入 {path}')


def _input_list(path: Path | None) -> Path | None:
    if path is not None:
        if not path.is_file():
            raise FileNotFoundError(f'名单不存在 {path}')
        return path.absolute()
    return None


@dataclass(frozen=True)
class _ScanOptions:
    skip_unreadable: _SkipUnreadable = False
    everest_version: Annotated[_Version, Parameter(help='按此版本检查 Everest 依赖')] = None
    celeste_version: Annotated[_Version, Parameter(help='按此版本检查 Celeste 依赖')] = None

    def on_error(self, error: ModScanError) -> None:
        if error.stage == ModScanStage.MANIFEST:
            print(f'警告 清单格式无效，使用 dummy 元数据 {format_error(error)}', file=sys.stderr)
            return
        if not self.skip_unreadable:
            raise error from error.cause
        print(f'警告 已跳过 {format_error(error)}', file=sys.stderr)

    def scan(
        self,
        game_dir: Path,
        *,
        whitelist: Path | None = None,
        blacklist: Path | None = None,
        whitelist_full_override: bool = False,
    ) -> ModManager:
        return ModManager.from_game_dir(
            game_dir,
            whitelist_path=_input_list(whitelist),
            temp_blacklist_path=_input_list(blacklist),
            whitelist_full_override=whitelist_full_override,
            builtin_versions=BuiltinVersions(
                game=self.celeste_version, mod_loader=self.everest_version
            ),
            on_error=self.on_error,
        )


type _Scan = Annotated[_ScanOptions, Parameter(name='*')]
_DEFAULT_SCAN = _ScanOptions()


def _inventory(game_dir: Path, skip_unreadable: bool) -> ModInventory:
    options = _ScanOptions(skip_unreadable)
    return ModScanner(game_dir, on_error=options.on_error).scan_manifests()


@app.command(name='list')
def list_mods(
    *, game_dir: GameDir, skip_unreadable: _SkipUnreadable = False, as_json: JsonOutput = False
) -> int:
    """列出 Mod 文件名、启用状态和各模块的名称与版本。

    包含已禁用的 Mod。清单缺失、空白或格式无效时使用 dummy 模块。
    有效的空列表 [] 不提供模块。要查看实际注册结果，用 berries mods load-order --modules。
    """
    output.show_inventory(_inventory(game_dir, skip_unreadable), as_json=as_json)
    return 0


@app.command
def load_order(
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    modules: bool = False,
    as_json: JsonOutput = False,
) -> int:
    """按静态推演的资源加载顺序列出 Mod。

    默认每个文件或目录仅出现一次。--modules 按注册顺序列出 file、清单下标 index、
    模块名 name 和版本 version。两种 order 都从 1 开始，同一 Mod 的模块可能分开注册。
    缺少预期的模块时，用 berries mods inspect 查看阻塞原因。

    Args:
        modules: 改为查看成功注册的模块。
    """
    loading = options.scan(game_dir).check().loading
    if modules:
        rows = (
            {'order': i, **inspection.provider(p)}
            for i, p in enumerate(loading.providers.values(), 1)
        )
    else:
        rows = ({'order': i, 'file': mod.filename} for i, mod in enumerate(loading.mods, 1))
    show_rows(rows, as_json=as_json)
    return 0


@app.command
def gaps(
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    scope: ModScope = 'installed',
    include_optional: _ShowOptional = False,
    missing_only: Annotated[bool, Parameter(help='只列出未由任何已安装 Mod 提供的模块')] = False,
    as_json: JsonOutput = False,
) -> int:
    """汇总缺失或无兼容版本的依赖。

    找到缺口时返回 1。已安装兼容版本但未启用时，用 berries mods check 排查。

        berries mods gaps --scope enabled --include-optional

    Args:
        scope: 限定声明方。installed 包括禁用项，enabled 仅启用项，loaded 仅已注册模块。
    """
    view = options.scan(game_dir).inspect()
    missing = view.gaps(scope=scope, include_optional=include_optional, missing_only=missing_only)
    if as_json:
        show_rows(
            (
                {'source': inspection.provider(dep.source), **inspection.requirement(dep)}
                for entries in missing.values()
                for dep in entries
            ),
            as_json=True,
        )
    else:
        output.show_gaps(missing)
    return int(bool(missing))


def _query_mod(graph: DepGraph, filename: str) -> ModInfo:
    if (mod := graph.mods.get(filename)) is None:
        raise ValueError(f'Unknown Mod filename: {filename!r}')
    return mod


@app.command(usage=f'Usage: berries mods inspect {_TARGET_USAGE}')
def inspect(
    *,
    game_dir: GameDir,
    targets: QueryTargets,
    options: _Scan = _DEFAULT_SCAN,
    include_optional: _ShowOptional = False,
    as_json: JsonOutput = False,
) -> int:
    """查看模块的启用与加载状态、直接依赖和阻塞根因。

    -n 查看全部同名候选，-f 查看同一 Mod 的所有模块。要递归查看声明，用 dependencies -r。

        berries mods inspect -n Example --include-optional --json
    """
    view = options.scan(game_dir).inspect()
    roots: list[Provider] = []
    for name, is_file in targets:
        if is_file:
            roots.extend(_query_mod(view.graph, name).iter_providers())
        elif providers := view.providers(name):
            roots.extend(providers)
        else:
            raise ValueError(f'Unknown module name: {name!r}')
    rows = (
        inspection.details(view, p, include_optional=include_optional) for p in dict.fromkeys(roots)
    )
    show_rows(rows, as_json=as_json)
    return 0


@app.command
def roots(
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    scope: ModScope = 'installed',
    as_json: JsonOutput = False,
) -> int:
    """列出指定范围中没有其他模块必需引用的模块。

    Args:
        scope: installed 包括禁用项，enabled 仅启用项，loaded 仅考虑已注册模块的实际绑定。
    """
    view = options.scan(game_dir).inspect()
    show_rows((inspection.module(view, p) for p in view.roots(scope=scope)), as_json=as_json)
    return 0


@app.command
def duplicates(
    *, game_dir: GameDir, options: _Scan = _DEFAULT_SCAN, as_json: JsonOutput = False
) -> int:
    """列出所有同名模块的版本和加载状态，包括已禁用的 Mod。"""
    view = options.scan(game_dir).inspect()
    show_rows(
        (inspection.module(view, p) for group in view.duplicates.values() for p in group),
        as_json=as_json,
    )
    return 0


@app.command
def orphans(
    filenames: _Filenames,
    /,
    *,
    game_dir: GameDir,
    skip_unreadable: _SkipUnreadable = False,
    enable_only: Annotated[bool, Parameter(help='只考虑当前启用的 Mod')] = False,
    as_json: JsonOutput = False,
) -> int:
    """预览移除指定文件后哪些必需依赖失去引用，并列出原引用者。"""
    manager = ModManager.from_inventory(_inventory(game_dir, skip_unreadable))
    impact = manager.disable_impact(filenames) if enable_only else manager.removal_impact(filenames)
    show_rows(
        (
            {'file': file, 'consumers': consumers}
            for file, consumers in impact.orphan_consumers.items()
        ),
        as_json=as_json,
    )
    return 0


@app.command(usage=f'Usage: berries mods dependencies {_TARGET_USAGE}')
def dependencies(
    *,
    game_dir: GameDir,
    targets: QueryTargets,
    skip_unreadable: _SkipUnreadable = False,
    recursive: _Traverse = False,
    include_optional: _ShowOptional = False,
    as_json: JsonOutput = False,
) -> int:
    """查询目标声明的依赖，包含已禁用的 Mod。

    默认只列直接必需依赖。未声明版本时显示 null，等价的重复声明保留第一次出现的原文。

        berries mods dependencies -f Example.zip -r --include-optional
    """
    graph = DepGraph(_inventory(game_dir, skip_unreadable).mods)
    roots: list[ModInfo | str] = []
    for name, is_file in targets:
        if is_file:
            roots.append(_query_mod(graph, name))
        elif name in graph.by_name:
            roots.append(name)
        else:
            raise ValueError(f'Unknown module name: {name!r}')
    output.show_declarations(
        graph.iter_dependencies(roots, recursive=recursive, include_optional=include_optional),
        as_json=as_json,
    )
    return 0


@app.command(usage=f'Usage: berries mods dependents {_TARGET_USAGE}')
def dependents(
    *,
    game_dir: GameDir,
    targets: QueryTargets,
    skip_unreadable: _SkipUnreadable = False,
    recursive: _Traverse = False,
    include_optional: _ShowOptional = False,
    as_json: JsonOutput = False,
) -> int:
    """查询依赖目标的模块，包含已禁用的 Mod。

    默认只列直接必需依赖。用 -n 可反查未安装的模块。

        berries mods dependents -n Helper -r
    """
    graph = DepGraph(_inventory(game_dir, skip_unreadable).mods)
    names: list[str] = []
    for name, is_file in targets:
        if is_file:
            names.extend(_query_mod(graph, name).module_names)
        else:
            names.append(name)
    output.show_declarations(
        graph.iter_dependents(names, recursive=recursive, include_optional=include_optional),
        as_json=as_json,
    )
    return 0


@app.command
def check(
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    conflicts: Conflicts = None,
    blacklist: Path | None = None,
    whitelist: Path | None = None,
    whitelist_full_override: bool = False,
) -> int:
    """诊断当前启用的 Mod，可指定 Everest 启动名单。

    检查缺失、禁用、版本不兼容、依赖阻塞、必需环和重名。白名单优先于两份黑名单，
    其余 Mod 仍按黑名单判断。可用 resolve 导出的名单预演加载。

        berries mods check --blacklist off.txt --whitelist on.txt

    Args:
        blacklist: 额外的临时黑名单路径。
        whitelist: 启动白名单路径。
        whitelist_full_override: 仅加载白名单。
    """
    manager = options.scan(
        game_dir,
        whitelist=whitelist,
        blacklist=blacklist,
        whitelist_full_override=whitelist_full_override,
    )
    result = manager.check()
    for rule in conflicts or ():
        if rule.matches(manager.graph, result.selection.enabled_set):
            output.show_conflict_warning(rule)
    output.show_check(result)
    return int(bool(result.issues))


@app.command
def add(
    paths: list[Path],
    /,
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    exclude: Excluded = None,
    conflicts: Conflicts = None,
    include_optional: _RequireOptional = False,
    max_cycle_rounds: MaxRounds = None,
) -> int:
    """预览添加本地 ZIP 或目录需要补齐的依赖，不安装文件。

    按当前文件名预演启用，传入 . 时取当前目录名。跳过读取失败的 Mod 仍占用文件名。

        berries mods add D:/Downloads/NewMap.zip
    """
    manager = options.scan(game_dir)
    plan = manager.add(
        paths,
        on_error=options.on_error,
        keep_disabled=exclude or (),
        conflicts=conflicts or (),
        include_optional=include_optional,
        max_cycle_rounds=max_cycle_rounds,
    )
    output.show_plan(plan)
    return int(not plan.can_apply())


@app.command
def remove(filenames: _Filenames, /, *, game_dir: GameDir, options: _Scan = _DEFAULT_SCAN) -> int:
    """预览删除后受影响的 Mod 和可移除的依赖，不删除文件。

    会保留已禁用 Mod 所需的依赖。候选仅按引用关系推断，可能包含你主动安装的 Mod。
    """
    plan = options.scan(game_dir).remove(filenames)
    output.show_plan(plan)
    return int(not plan.can_apply())


@app.command(usage=f'Usage: berries mods resolve {_TARGET_USAGE}')
def resolve(
    *,
    game_dir: GameDir,
    name: Annotated[
        list[str] | None, Parameter(alias='-n', metavar='NAME', group=_RESOLVE_TARGETS)
    ] = None,
    file: Annotated[
        list[Filename] | None, Parameter(alias='-f', metavar='FILE', group=_RESOLVE_TARGETS)
    ] = None,
    options: _Scan = _DEFAULT_SCAN,
    incremental: bool = False,
    exclude: Excluded = None,
    conflicts: Conflicts = None,
    include_optional: _RequireOptional = False,
    max_cycle_rounds: MaxRounds = None,
    blacklist: Path | None = None,
    whitelist: Path | None = None,
) -> int:
    """从指定目标和必需依赖生成黑白名单。

    默认从空选择开始，先展开模块目标，再展开固定文件。默认打印两份名单，
    指定路径时只新建相应文件，不覆盖已有文件。求解冲突、超限或加载失败时不导出。
    首次选择和每次回溯各算一轮，超限后可提高 --max-cycle-rounds 再试。

    要复现结果，给 Everest 同时传入两份名单，或开启 WhitelistFullOverride 后只传白名单。

        berries mods resolve -n Example -f Tool.zip -x Old.zip --conflict A B
        berries mods resolve -n Example --blacklist off.txt --whitelist on.txt

    Args:
        name: 指定模块名，由求解器选择提供该模块的 Mod，可重复。
        file: 固定启用指定的 ZIP 文件名或目录名，可重复。
        incremental: 保留已启用的 Mod，只展开本次请求的依赖。
        blacklist: 列出未选中的 Mod，含跳过的文件。
        whitelist: 列出全部选中的 Mod。
    """
    manager = options.scan(game_dir)
    plan = manager.resolve(
        name or (),
        incremental=incremental,
        keep_enabled=file or (),
        keep_disabled=exclude or (),
        conflicts=conflicts or (),
        include_optional=include_optional,
        max_cycle_rounds=max_cycle_rounds,
    )
    output.show_plan(plan)
    if not plan.can_apply():
        return 1
    _export(plan.selection, blacklist, whitelist, manager.skipped_filenames)
    return 0


def _enable_defaults(app: App, commands: tuple[str, ...], arguments: ArgumentCollection) -> None:
    """Only recursive activation invokes the solver. Explicit budgets still need validation."""
    recursive = arguments.match('--recursive')[0].convert() is True
    defaults(app, commands, arguments, exclude=() if recursive else ('max_cycle_rounds',))


@app.command(config=_enable_defaults)
def enable(
    filenames: _Filenames,
    /,
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    recursive: _Recursive = False,
    exclude: Excluded = None,
    conflicts: Conflicts = None,
    include_optional: _RequireOptional = False,
    max_cycle_rounds: MaxRounds = None,
    apply: _Apply = False,
    allow_issues: _AllowIssues = False,
) -> int:
    """启用指定的 Mod，默认只预览。

    --exclude、--conflict、--include-optional 和 --max-cycle-rounds 需配合 -r。

        berries mods enable Example.zip -r
        berries mods enable Example.zip -r --apply

    Args:
        recursive: 固定目标文件并补齐必需依赖，不用其他同名候选替换目标。
    """
    plan = options.scan(game_dir).enable(
        filenames,
        recursive=recursive,
        keep_disabled=exclude or (),
        conflicts=conflicts or (),
        include_optional=include_optional,
        max_cycle_rounds=max_cycle_rounds,
    )
    return _apply_switch(game_dir, plan, apply=apply, allow_issues=allow_issues)


@app.command
def disable(
    filenames: _Filenames,
    /,
    *,
    game_dir: GameDir,
    options: _Scan = _DEFAULT_SCAN,
    recursive: _Recursive = False,
    dependents: bool = False,
    apply: _Apply = False,
    allow_issues: _AllowIssues = False,
) -> int:
    """禁用指定的 Mod，默认只预览。

    -r 和 --dependents 可组合。若跳过了读取失败的 Mod，请先核对预览中失去引用的依赖。

        berries mods disable Helper.zip --dependents -r

    Args:
        recursive: 一并禁用不再被其他已启用的 Mod 需要的必需依赖。
        dependents: 一并禁用依赖目标的已启用 Mod。
    """
    plan = options.scan(game_dir).disable(filenames, recursive=recursive, dependents=dependents)
    return _apply_switch(game_dir, plan, apply=apply, allow_issues=allow_issues)


def _apply_switch(
    game_dir: Path, plan: ModEnablePlan | ModDisablePlan, *, apply: bool, allow_issues: bool
) -> int:
    output.show_plan(plan)
    if not plan.can_apply(allow_issues=allow_issues):
        if apply:
            print('计划未通过检查，未写入黑名单', file=sys.stderr)
        return 1
    if not apply:
        print('仅预览，使用 --apply 写入黑名单')
    elif plan.changes.to_enable or plan.changes.to_disable:
        path = mods_dir(game_dir) / BLACKLIST_FILENAME
        try:
            orig = path.read_bytes()
        except FileNotFoundError:
            orig = b''
        try:
            updated = update_list(orig, add=plan.changes.to_disable, remove=plan.changes.to_enable)
        except UnicodeDecodeError as error:
            error.add_note(f'While updating Everest file list {path}.')
            raise
        if updated != orig:
            path.write_bytes(updated)
            print(f'已更新 {path}')
    return int(bool(plan.issues))
