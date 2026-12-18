"""CLI presentation and explicit write boundary for Mod management."""

import argparse
import sys
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

from berries.game.everest import Version
from berries.game.mod_scan import ModScanError, ModScanStage
from berries.utils import format_error

from . import cli_output as output
from .constraints import ModConflict
from .lists import BLACKLIST_FILENAME, apply_blacklist_changes, encode_list, render_list
from .local import MODS_DIRNAME
from .management import ModManager
from .plans import ModDisablePlan, ModEnablePlan, ModSelection

_COMMANDS = {
    'list': '列出包名、启用状态、模块名和版本',
    'gaps': '按模块汇总缺失或无兼容版本的依赖，默认包含禁用包',
    'dependencies': '查询目标声明的依赖，包含禁用包',
    'dependents': '查询哪些模块依赖目标，包含禁用包',
    'check': '诊断当前启用的 Mod，可指定 Everest 启动名单',
    'enable': '启用指定包，默认只预览',
    'disable': '禁用指定包，默认只预览',
    'add': '预览添加本地 ZIP 或目录需要补齐的依赖，不安装文件',
    'remove': '预览删除后受影响的包和可移除的依赖，不删除文件',
    'resolve': '从指定目标和必需依赖生成独立的黑白名单',
}


def add_mod_commands(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest='action', required=True)
    for action, description in _COMMANDS.items():
        cmd = commands.add_parser(action, help=description, description=description)
        cmd.add_argument('game_dir', type=Path, help='包含 Mods 的游戏目录')
        cmd.add_argument(
            '--skip-unreadable',
            action='store_true',
            help='警告并跳过无法打开或解码的包，清单格式错误仍使用 dummy 元数据',
        )
        if action not in ('list', 'gaps', 'dependencies', 'dependents'):
            cmd.add_argument(
                '--everest-version', type=Version.parse, help='按此版本检查 Everest 依赖'
            )
            cmd.add_argument(
                '--celeste-version', type=Version.parse, help='按此版本检查 Celeste 依赖'
            )
        if action == 'add':
            cmd.add_argument('paths', nargs='+', type=Path, help='待添加的 ZIP 或目录路径')
        elif action not in ('list', 'check', 'gaps'):
            cmd.add_argument(
                'targets', nargs='+', help='精确模块名或包文件名，可加 name: 或 file: 前缀'
            )
        if action == 'gaps':
            cmd.add_argument(
                '--scope',
                choices=('installed', 'enabled'),
                default='installed',
                help='按全部已安装包或仅启用包的声明汇总',
            )
            cmd.add_argument(
                '--include-optional', action='store_true', help='同时列出可选依赖的缺口'
            )
        if action in ('enable', 'resolve', 'add'):
            cmd.add_argument(
                '--max-cycle-rounds',
                type=int,
                metavar='N',
                help='遇到必需依赖环或加载失败时最多求解 N 轮，含首轮，默认取 32 和包数的较大值，enable 需配合 -r',
            )
        if action in ('enable', 'resolve'):
            cmd.add_argument(
                '--include-optional',
                action='store_true',
                help='一并要求已安装且版本兼容的可选依赖，enable 需配合 -r',
            )
        if action in ('check', 'resolve'):
            cmd.add_argument(
                '--conflict',
                action='append',
                nargs=2,
                metavar=('A', 'B'),
                default=[],
                help='一对模块名或 file:文件名，可重复。check 仅警告，resolve 禁止共存',
            )
        if action in ('dependencies', 'dependents'):
            cmd.add_argument('-r', '--recursive', action='store_true', help='递归展开依赖声明')
            cmd.add_argument('--include-optional', action='store_true', help='包含可选依赖')
        if action in ('enable', 'disable'):
            cmd.add_argument(
                '-r',
                '--recursive',
                action='store_true',
                help='一并启用必需依赖'
                if action == 'enable'
                else '一并禁用不再被其他启用包需要的必需依赖',
            )
            cmd.add_argument('--apply', action='store_true', help='写入 Mods/blacklist.txt')
            cmd.add_argument(
                '--allow-issues',
                action='store_true',
                help='允许写入仍有加载问题的方案，求解失败时仍不写入',
            )
        if action == 'disable':
            cmd.add_argument('--dependents', action='store_true', help='一并禁用依赖目标的启用包')
        if action == 'check':
            cmd.add_argument('--blacklist', type=Path, help='额外的临时黑名单路径')
            cmd.add_argument('--whitelist', type=Path, help='启动白名单路径')
            cmd.add_argument('--whitelist-full-override', action='store_true', help='仅加载白名单')
        if action == 'resolve':
            cmd.add_argument(
                '--keep-enabled', action='append', default=[], help='额外要求启用的目标，可重复'
            )
            cmd.add_argument(
                '--keep-disabled', action='append', default=[], help='必须禁用的文件或模块，可重复'
            )
            cmd.add_argument('--blacklist', type=Path, help='新建黑名单文件')
            cmd.add_argument('--whitelist', type=Path, help='新建白名单文件')


def _export(
    selection: ModSelection,
    blacklist: Path | None,
    whitelist: Path | None,
    skipped: tuple[str, ...],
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
            # Skipped packages are still physically present in Everest's Mods directory.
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


@dataclass
class _ScanDiagnostics:
    skip_unreadable: bool

    def __call__(self, error: ModScanError) -> None:
        if error.stage == ModScanStage.MANIFEST:
            print(f'警告 清单格式无效，使用 dummy 元数据 {format_error(error)}', file=sys.stderr)
            return
        if not self.skip_unreadable:
            raise error from error.cause
        print(f'警告 已跳过 {format_error(error)}', file=sys.stderr)


def _scan(args: argparse.Namespace, diagnostics: _ScanDiagnostics) -> ModManager:
    versions: dict[str, Version] = {}
    if args.action not in ('list', 'gaps', 'dependencies', 'dependents'):
        if args.everest_version is not None:
            versions['Everest'] = args.everest_version
        if args.celeste_version is not None:
            versions['Celeste'] = args.celeste_version
    check_lists = args.action == 'check'
    return ModManager.from_game_dir(
        args.game_dir,
        whitelist_path=_input_list(args.whitelist) if check_lists else None,
        temporary_blacklist_path=_input_list(args.blacklist) if check_lists else None,
        whitelist_full_override=check_lists and args.whitelist_full_override,
        builtin_versions=versions,
        on_error=diagnostics,
    )


def _conflicts(args: argparse.Namespace) -> list[ModConflict]:
    return [ModConflict((a, b), f'{a} 与 {b} 同时启用') for a, b in args.conflict]


def run_mod_command(args: argparse.Namespace) -> int:
    diagnostics = _ScanDiagnostics(args.skip_unreadable)
    manager = _scan(args, diagnostics)
    match args.action:
        case 'list':
            output.show_inventory(manager)
        case 'gaps':
            gaps = manager.inspect().gaps(scope=args.scope, include_optional=args.include_optional)
            output.show_gaps(gaps)
            return int(bool(gaps))
        case 'dependencies' | 'dependents':
            query = (
                manager.iter_dependencies
                if args.action == 'dependencies'
                else manager.iter_dependents
            )
            output.show_declarations(
                query(
                    args.targets, recursive=args.recursive, include_optional=args.include_optional
                )
            )
        case 'check':
            check = manager.check()
            for rule in _conflicts(args):
                if rule.matches(manager.graph, check.selection.enabled_set):
                    print(f'警告 {rule.message}', file=sys.stderr)
            output.show_check(check)
            return int(bool(check.issues))
        case 'add':
            addition = manager.add(
                args.paths, on_error=diagnostics, max_cycle_rounds=args.max_cycle_rounds
            )
            output.show_files('拟添加', addition.added)
            output.show_plan(addition.plan)
            return int(not addition.plan.can_apply())
        case 'remove':
            removal = manager.remove(args.targets)
            output.show_files('拟移除', removal.removed)
            output.show_impact(removal.impact, '可移除依赖')
            output.show_check(removal.check)
            return int(bool(removal.issues))
        case 'resolve':
            plan = manager.resolve(
                args.targets,
                keep_enabled=args.keep_enabled,
                keep_disabled=args.keep_disabled,
                conflicts=_conflicts(args),
                include_optional=args.include_optional,
                max_cycle_rounds=args.max_cycle_rounds,
            )
            output.show_plan(plan, graph=manager.graph)
            if not plan.can_apply():
                return 1
            _export(plan.selection, args.blacklist, args.whitelist, manager.skipped_filenames)
        case 'enable':
            plan = manager.enable(
                args.targets,
                recursive=args.recursive,
                include_optional=args.include_optional,
                max_cycle_rounds=args.max_cycle_rounds,
            )
            return _apply_switch(args, plan)
        case 'disable':
            plan = manager.disable(
                args.targets, recursive=args.recursive, dependents=args.dependents
            )
            return _apply_switch(args, plan)
        case _:
            raise ValueError(args.action)
    return 0


def _apply_switch(args: argparse.Namespace, plan: ModEnablePlan | ModDisablePlan) -> int:
    output.show_plan(plan)
    if not plan.can_apply(allow_issues=args.allow_issues):
        if args.apply:
            print('计划未通过检查，未写入黑名单', file=sys.stderr)
        return 1
    if not args.apply:
        print('仅预览，使用 --apply 写入黑名单')
    elif plan.changes.to_enable or plan.changes.to_disable:
        path: Path = args.game_dir / MODS_DIRNAME / BLACKLIST_FILENAME
        try:
            original = path.read_bytes()
        except FileNotFoundError:
            original = b''
        try:
            updated = apply_blacklist_changes(original, plan.changes)
        except UnicodeDecodeError as error:
            error.add_note(f'While updating Everest file list {path}.')
            raise
        if updated != original:
            path.write_bytes(updated)
            print(f'已更新 {path}')
    return int(bool(plan.issues))
