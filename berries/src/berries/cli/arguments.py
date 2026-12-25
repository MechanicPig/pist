"""Shared CLI parameter types and conversions."""

lazy from pathlib import Path
lazy from typing import Annotated

lazy from cyclopts import Parameter, convert

type GameDir = Annotated[
    Path, Parameter(alias='-g', help='游戏安装目录，可用 berries config set -g 保存默认值')
]
type JsonOutput = Annotated[
    bool, Parameter(name='--json', negative='--no-json', help='以 JSON 输出结果')
]

# Cyclopts normally rounds fractional values when converting to int.
type DecimalInt = Annotated[int, Parameter(converter=lambda _, tokens: int(tokens[0].value))]
type MaxRounds = Annotated[
    DecimalInt | None,
    Parameter(metavar='N', help='求解总轮数上限，正整数，默认取 32 与 Mod 数量的较大值'),
]

# Cyclopts passes the non-optional hint to a custom converter. Only omission means None.
type OptionalChoice[T] = Annotated[T | None, Parameter(converter=convert)]
