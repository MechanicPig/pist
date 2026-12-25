"""Build a local Mod list and preview a profile without changing the installation."""

import argparse
from pathlib import Path

from berries.game.mods import ModManager
from berries.game.mods.dependencies import ModConflictRule
from berries.game.mods.manifest import DEFAULT_VERSION
lazy from berries.game.mods.inventory import Provider
lazy from berries.game.mods.management import ModView


def show_details(view: ModView, provider: Provider) -> None:
    row = view[provider]
    users = {d.source for d in view.dependents(provider, scope='enabled')}
    print(
        f'{row.name} ({row.filename}) enabled={row.enabled} loaded={row.loaded} users={len(users)}'
    )
    for dep in view.dependencies(provider):
        kind = 'optional' if dep.optional else 'required'
        required = dep.spec.version or DEFAULT_VERSION
        current = dep.current_version
        print(
            f'  {kind} {dep.name} {required.text} '
            f'[{dep.state}] current={current.text if current is not None else "?"}'
        )
    for issue in view.issues_for(provider, recursive=True):
        print(f'  [{issue.kind}] {issue.filename} {issue.name}')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game_dir', type=Path)
    parser.add_argument('name', help='Exact module name')
    parser.add_argument('--conflicts-with', metavar='NAME', help='Warn if both are enabled')
    parser.add_argument(
        '--disable-other',
        action='store_true',
        help='Preview disabling the other module, retaining unrelated files',
    )
    args = parser.parse_args()
    if args.disable_other and not args.conflicts_with:
        parser.error('--disable-other requires --conflicts-with')
    if args.conflicts_with == args.name:
        parser.error('--conflicts-with must name a different module')

    manager = ModManager.from_game_dir(args.game_dir)
    view = manager.inspect()
    print(f'{len(view.modules)} entries, {len(view.duplicates)} repeated names')
    for name, missing in view.missing.items():
        print('Missing', name, 'required by', [d.source.name for d in missing])

    providers = view.providers(args.name)
    if not providers:
        parser.error(f'Unknown module {args.name!r}')
    for provider in providers:
        show_details(view, provider)

    plan = manager.resolve(args.name, incremental=True)
    if args.conflicts_with:
        other = args.conflicts_with
        rule = ModConflictRule(args.name, other)
        if rule.matches(manager.graph, plan.selection.enabled_set):
            print('Warning', f'{args.name} and {other} conflict')
            if args.disable_other:
                # Keep all other files explicitly. A consumer that still requires
                # this module will cause a conflict instead of being silently dropped.
                excluded = dict.fromkeys(p.filename for p in view.providers(other))
                plan = manager.resolve(
                    args.name,
                    keep_enabled=(f for f in manager.selection.enabled if f not in excluded),
                    keep_disabled=excluded,
                    conflicts=[rule],
                )
    if plan.can_apply():
        print('Enable', plan.changes.to_enable)
        print('Disable', plan.changes.to_disable)
    else:
        print('Blocked', plan.resolution_issues, plan.issues)


if __name__ == '__main__':
    main()
