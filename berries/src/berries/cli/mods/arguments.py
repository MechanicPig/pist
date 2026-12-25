"""Convert explicit Mod options in command-line order."""

from itertools import batched
lazy from collections.abc import Iterable
lazy from typing import Annotated

lazy from cyclopts import Parameter, Token

from berries.game.mods.dependencies import ModConflictRule


def _validate_filename(filename: str) -> None:
    """A mod is one entry under Mods."""
    if filename in ('', '.', '..') or '/' in filename or '\0' in filename:
        raise ValueError(f'Invalid Mod filename: {filename!r}')


def _selectors(_: object, tokens: Iterable[Token]) -> list[tuple[str, bool]]:
    targets: list[tuple[str, bool]] = []
    for token in tokens:
        is_file = token.keyword in ('-f', '--file')
        if is_file:
            _validate_filename(token.value)
        targets.append((token.value, is_file))
    return targets


def _conflicts(_: object, tokens: Iterable[Token]) -> list[ModConflictRule]:
    return [ModConflictRule(a.value, b.value) for a, b in batched(tokens, 2, strict=True)]


type Filename = Annotated[str, Parameter(validator=lambda _, value: _validate_filename(value))]
type Excluded = Annotated[
    list[Filename] | None,
    Parameter(alias='-x', metavar='FILE', help='排除指定的 ZIP 文件名或目录名，可重复'),
]
type QueryTargets = Annotated[
    list[tuple[str, bool]],
    Parameter(
        name=('--name', '--file'),
        alias=('-n', '-f'),
        converter=_selectors,
        n_tokens=1,
        metavar='TARGET',
        help='-n 指定模块名，-f 指定 Mod 文件名或目录名，可按请求顺序混用、重复',
    ),
]
type Conflicts = Annotated[
    list[ModConflictRule] | None,
    Parameter(
        name='--conflict',
        converter=_conflicts,
        n_tokens=2,
        accepts_keys=False,
        metavar='A B',
        help='指定两个冲突的模块名，可重复。check 警告，求解时禁止共存',
    ),
]
