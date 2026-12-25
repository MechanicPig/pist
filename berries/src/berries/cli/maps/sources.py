"""Select physical map inputs or a single assembled SID without extracting ZIPs."""

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
lazy from collections.abc import Iterator, Sequence

import berries.filesystem as fs
from berries.game import content
from berries.game.levels import LevelSide
from berries.game.map_data import MapData
from berries.game.maps import ModMap
lazy from berries.cli.output import Record

from .catalog import find_map, source_path


@dataclass(frozen=True)
class MapSource:
    """Borrow a root only for the duration of one iteration."""

    path: Path
    root: fs.FSPath
    member: PurePosixPath
    everest_room_tags: bool = True

    def location(self) -> Record:
        return {'source': str(self.path), 'map': self.member.as_posix()}

    def read(self) -> MapData:
        file = self.root / self.member
        try:
            return MapData.from_bin(file.read_bytes(), allow_trailing=True)
        except (ValueError,) + fs.read_errors(file) as error:
            raise ValueError(f'无法读取地图 {fs.location(file)}，{error}') from error

    def sidecar(self) -> str | None:
        file = self.root / self.member.with_suffix('.meta.yaml')
        try:
            return file.read_text(encoding='utf-8-sig') if file.is_file() else None
        except (UnicodeError,) + fs.read_errors(file) as error:
            raise ValueError(f'无法读取地图元数据 {fs.location(file)}，{error}') from error


def _maps_under(directory: Path) -> Iterator[PurePosixPath]:
    """Also support arbitrary directories of loose BINs, such as a chapter under Maps."""

    def fail(error: OSError) -> None:
        raise error

    for parent, dirs, files in directory.walk(on_error=fail):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for name in sorted(files):
            if name.endswith('.bin') and not name.startswith('.'):
                yield PurePosixPath((parent / name).relative_to(directory))


def _from_path(path: Path) -> Iterator[MapSource]:
    if path.is_file() and path.suffix == '.bin':
        yield MapSource(path, path.parent, PurePosixPath(path.name))
        return
    if path.is_dir() and content.find_exact_child(path, 'Maps') is None:
        for member in _maps_under(path):
            yield MapSource(path, path, member)
        return
    with content.open_root(path) as root:
        for member in content.iter_map_files(root):
            yield MapSource(path, root, member)


def select(
    sources: Sequence[Path],
    *,
    sid: str | None,
    side: LevelSide | None,
    game_dir: Path | None,
    pattern: str | None,
) -> Iterator[MapSource]:
    if sid is not None:
        if sources or pattern is not None:
            raise ValueError('--sid 不能与路径或 --map 同时使用')
        if game_dir is None:
            raise ValueError('按 SID 查询需要 -g 游戏目录，可用 berries config set -g 保存')
        asset = find_map(game_dir, sid, LevelSide.A if side is None else side)
        with asset.open_root() as root:
            yield MapSource(source_path(asset), root, asset.file_path, isinstance(asset, ModMap))
        return
    if side is not None:
        raise ValueError('--side 需要配合 --sid')
    if not sources:
        raise ValueError('请提供 .bin、目录、Mod ZIP 路径或 --sid')
    for path in sources:
        found = False
        try:
            for item in _from_path(path):
                if pattern is None or fnmatchcase(item.member.as_posix(), pattern):
                    found = True
                    yield item
        except (content.BadContentEntry, OSError, ValueError) as error:
            error.add_note(f'地图来源 {path}')
            raise
        if not found:
            raise ValueError(f'{path} 中没有匹配的地图')
