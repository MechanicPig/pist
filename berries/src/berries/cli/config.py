"""Resolve explicit CLI arguments, project defaults and user defaults in that order."""

from itertools import chain
from pathlib import Path
from typing import Annotated, Literal
lazy from collections.abc import Collection

from cyclopts import App, config
from pydantic import BaseModel, Field, ValidationError, field_validator
lazy from cyclopts import ArgumentCollection, Parameter

from berries.game.version import Version
from berries.paths import berries_dir
from berries.pydantic_types import NonEmptyStr

lazy from .arguments import GameDir, MaxRounds, OptionalChoice

app = App(name='config', version_flags=(), config=())

type _Output = Literal['text', 'json']
type _Project = Annotated[bool, Parameter(help='仅修改当前项目的 .berries-cli.json')]


class Settings(BaseModel, frozen=True, extra='forbid'):
    """Shared defaults for read-only queries and explicit planning commands."""

    game_dir: Path | None = None
    lang: NonEmptyStr | None = None
    output: _Output | None = None
    celeste_version: str | None = None
    everest_version: str | None = None
    max_cycle_rounds: Annotated[int, Field(strict=True, gt=0)] | None = None

    @field_validator('game_dir')
    @classmethod
    def _absolute(cls, value: Path | None) -> Path | None:
        if value is not None and not value.is_absolute():
            raise ValueError('配置文件中的游戏目录必须是绝对路径')
        return value

    @field_validator('celeste_version', 'everest_version')
    @classmethod
    def _version(cls, value: str | None) -> str | None:
        return Version(value).text if value is not None else None


def _path(*, project: bool) -> Path:
    if not project:
        return berries_dir() / 'berries-cli.json'
    cwd = Path.cwd()
    for directory in chain((cwd,), cwd.parents):
        path = directory / '.berries-cli.json'
        if path.exists() or (directory / '.git').exists():
            return path
    return cwd / '.berries-cli.json'


def _load(path: Path) -> Settings:
    try:
        return Settings.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return Settings()
    except ValidationError as error:
        error.add_note(f'读取配置文件 {path} 时出错')
        raise


def _defaults_by_path() -> dict[Path, dict[str, str | int]]:
    """Keep the source of each effective default for both Cyclopts and config show."""
    project = _path(project=True)
    user = _path(project=False)
    overrides = _load(project).model_dump(mode='json', exclude_none=True)
    inherited = _load(user).model_dump(mode='json', exclude_none=True, exclude=set(overrides))
    return {project: overrides, user: inherited}


def defaults(
    app: App,
    commands: tuple[str, ...],
    arguments: ArgumentCollection,
    *,
    exclude: Collection[str] = (),
) -> None:
    """Let Cyclopts bind explicit arguments first and fill only missing options."""
    for path, values in _defaults_by_path().items():
        for key in exclude:
            values.pop(key, None)
        if values.pop('output', None) == 'json':
            values['json'] = True
        if values:
            source = config.Dict(
                values, allow_unknown=True, use_commands_as_keys=False, source=str(path)
            )
            source(app, commands, arguments)


def _save(path: Path, settings: Settings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(settings.model_dump_json(indent=2, exclude_none=True) + '\n', encoding='utf-8')
    print(f'已保存 {path}')


@app.command
def show() -> int:
    """按来源显示生效的默认参数，项目配置优先于用户配置。"""
    sources = _defaults_by_path()
    for path, values in sources.items():
        print(path)
        for key, value in values.items():
            print(f'  {key.replace("_", "-")} = {value}')
    if not any(sources.values()):
        print('尚未设置默认参数')
    return 0


@app.command(name='set')
def set_defaults(
    *,
    project: _Project = False,
    game_dir: Annotated[
        GameDir | None, Parameter(help='Celeste 游戏安装目录，按绝对路径保存')
    ] = None,
    lang: str | None = None,
    output: OptionalChoice[_Output] = None,
    celeste_version: str | None = None,
    everest_version: str | None = None,
    max_cycle_rounds: MaxRounds = None,
) -> int:
    """只更新给出的默认参数，默认写入用户配置。

    --project 沿用最近的项目配置。没有时在 Git 仓库根目录创建，仓库外在当前目录创建。
    游戏路径相对于当前目录解析。版本设置在切换游戏目录后仍然生效。

        berries config set -g "D:/Games/Celeste" --lang zh-cn
        berries config set --project --output json --max-cycle-rounds 64

    Args:
        lang: 地图标题和 Dialog 查询语言，如 zh-cn 或 en。
        output: 支持 --json 的查询命令使用的默认输出格式。
        celeste_version: Mod 依赖检查使用的 Celeste 版本。
        everest_version: Mod 依赖检查使用的 Everest 版本。
    """
    if game_dir is not None:
        game_dir = game_dir.expanduser().resolve()
        if not game_dir.is_dir():
            raise ValueError(f'游戏目录不存在 {game_dir}')
    changes = Settings(
        game_dir=game_dir,
        lang=lang,
        output=output,
        celeste_version=celeste_version,
        everest_version=everest_version,
        max_cycle_rounds=max_cycle_rounds,
    ).model_dump(exclude_none=True)
    if not changes:
        raise ValueError('请至少指定一项默认参数')
    path = _path(project=project)
    _save(path, _load(path).model_copy(update=changes))
    return 0


type _Key = Literal[
    'game-dir', 'lang', 'output', 'celeste-version', 'everest-version', 'max-cycle-rounds'
]


@app.command
def unset(keys: list[_Key], /, *, project: _Project = False) -> int:
    """清除指定的默认参数，默认修改用户配置。

    清除项目设置后，该项恢复用户设置或内置默认值。可以同时清除多项。

        berries config unset --project output max-cycle-rounds
    """
    path = _path(project=project)
    settings = _load(path)
    updated = settings.model_copy(update={key.replace('-', '_'): None for key in keys})
    if updated != settings:
        _save(path, updated)
    return 0
