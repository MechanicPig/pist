import os
from io import BytesIO
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import assert_type
from zipfile import ZipFile
lazy from typing import Self

import pytest

import berries.filesystem as fs
lazy from berries.types import StrPath


def test_zip_relative_to_host_preserves_the_boundary_after_close(tmp_path: Path) -> None:
    source = tmp_path / 'b.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('file.bin', b'bytes')

    with fs.ZipFileSystem(source) as filesystem:
        member = filesystem.root / 'file.bin'
        relative = assert_type(member.relative_to(tmp_path), fs.CompositePath)
        internal = assert_type(member.relative_to(filesystem.root), PurePosixPath)
        assert internal == PurePosixPath('file.bin')
        assert member.is_relative_to(tmp_path)
        assert not member.is_relative_to(tmp_path / 'other')
        with pytest.raises(ValueError):
            member.relative_to(tmp_path / 'other')
        assert member.read_bytes() == b'bytes'
        absolute = member.as_composite()

    assert relative == fs.CompositePath(PurePath('b.zip'), PurePosixPath('file.bin'))
    assert str(relative) == 'b.zip!/file.bin'
    assert not relative.is_absolute()
    assert absolute.is_absolute()
    assert tmp_path / relative == absolute
    assert absolute.relative_to(tmp_path) == relative
    assert source / absolute.relative_to(source) == absolute
    assert not isinstance(relative, os.PathLike)


def test_relative_archive_keeps_its_original_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = Path('b.zip')
    with ZipFile(source, 'w') as archive:
        archive.writestr('file.bin', b'bytes')
    with fs.ZipFileSystem(source) as filesystem:
        member = filesystem.root / 'file.bin'
        assert member.relative_to(Path()) == member.as_composite()
        assert not member.is_relative_to(tmp_path)


def test_composite_path_uses_each_layers_own_identity() -> None:
    outer = PureWindowsPath('D:/Mods/Example.data')
    member = fs.CompositePath(outer, PurePosixPath('Maps/A.bin'))
    same = fs.CompositePath(PureWindowsPath('d:/mods/example.data'), PurePosixPath('Maps/A.bin'))
    different = fs.CompositePath(outer, PurePosixPath('Maps/a.bin'))
    assert member == same
    assert len({member, same, different}) == 2
    assert member.relative_to(PureWindowsPath('D:/MODS')).outer == PureWindowsPath('Example.data')
    assert not member.is_relative_to(PureWindowsPath('E:/Mods'))
    assert not member.is_relative_to(different)
    assert not member.is_relative_to(fs.CompositePath(outer, PurePosixPath('maps')))
    assert member.relative_to(member) == PurePosixPath()


def test_inner_root_is_the_container_in_its_parent_directory() -> None:
    outer = PureWindowsPath('D:/Mods/Example.zip')
    root = fs.CompositePath(outer, PurePosixPath())
    path = root.joinpath('Maps', 'A.test.bin')
    assert str(root) == r'D:\Mods\Example.zip!/'
    assert root.name == 'Example.zip'
    assert root.stem == 'Example'
    assert root.suffix == '.zip'
    assert root.parent == outer.parent
    assert root.with_name('Other.zip').outer == outer.with_name('Other.zip')
    assert root.with_suffix('.tar').outer == outer.with_suffix('.tar')
    assert path.name == 'A.test.bin'
    assert path.stem == 'A.test'
    assert path.suffix == '.bin'
    assert path.parent == root / 'Maps'
    assert path.parent.parent == root
    assert path.with_name('B.bin') == root / 'Maps/B.bin'
    assert path.with_suffix('.txt') == root / 'Maps/A.test.txt'
    assert path.relative_to(root) == PurePosixPath('Maps/A.test.bin')


def test_nested_relative_paths_recompose_across_each_boundary() -> None:
    base = PureWindowsPath('D:/Games')
    bundle = fs.CompositePath(base / 'Mods/Bundle', PurePosixPath())
    folder = bundle / 'packs'
    inner = fs.CompositePath(folder / 'one.tar', PurePosixPath())
    path = inner / 'Maps/A.bin'
    assert str(path) == r'D:\Games\Mods\Bundle!/packs/one.tar!/Maps/A.bin'
    assert inner.parent == folder
    assert path.relative_to(inner) == PurePosixPath('Maps/A.bin')
    assert path.relative_to(folder) == fs.CompositePath(
        PurePosixPath('one.tar'), PurePosixPath('Maps/A.bin')
    )
    assert path.relative_to(base) == fs.CompositePath(
        fs.CompositePath(PureWindowsPath('Mods/Bundle'), PurePosixPath('packs/one.tar')),
        PurePosixPath('Maps/A.bin'),
    )
    assert base / path.relative_to(base) == path
    for ancestor in (bundle, folder, inner, path.parent, path):
        assert path.is_relative_to(ancestor)
        assert ancestor / path.relative_to(ancestor) == path
    assert not folder.is_relative_to(inner)
    assert not path.is_relative_to(fs.CompositePath(folder / 'two.tar', PurePosixPath()))


def test_joinpath_batches_segments_within_each_layer() -> None:
    calls: list[tuple[StrPath, ...]] = []

    class TracedPath(PurePosixPath):
        def joinpath(self, *parts: StrPath) -> Self:
            calls.append(parts)
            return super().joinpath(*parts)

    root = fs.CompositePath(PureWindowsPath('D:/Pack.zip'), TracedPath())
    archive = TracedPath('inner.zip')
    member = fs.CompositePath(archive, TracedPath('Maps'))
    assert root.joinpath() is root
    path = root.joinpath('packs', 'extra', member, 'Chapter', 'A.bin')
    assert str(path) == r'D:\Pack.zip!/packs/extra/inner.zip!/Maps/Chapter/A.bin'
    assert calls == [('packs', 'extra', archive), ('Chapter', 'A.bin')]


def test_composite_join_handles_a_subclass_declining_reflected_division() -> None:
    class RelativePath(fs.CompositePath):
        def __rtruediv__(self, base: PurePath | fs.CompositePath) -> fs.CompositePath:
            return NotImplemented

    folder = fs.CompositePath(PureWindowsPath('D:/Pack.zip'), PurePosixPath('packs'))
    member = RelativePath(PurePosixPath('inner.zip'), PurePosixPath('Maps/A.bin'))
    assert folder / member == fs.CompositePath(folder / 'inner.zip', member.inner)


def test_division_uses_joinpath_once_across_a_container_boundary() -> None:
    class PackRoot(fs.CompositePath):
        def joinpath(self, *parts: StrPath | fs.CompositePath) -> fs.CompositePath:
            return super().joinpath('packs', *parts)

    root = PackRoot(PureWindowsPath('D:/Pack.zip'), PurePosixPath())
    member = fs.CompositePath(PurePosixPath('inner.zip'), PurePosixPath('Maps'))
    archive = fs.CompositePath(root.outer, PurePosixPath('packs/inner.zip'))
    assert root / member == fs.CompositePath(archive, PurePosixPath('Maps'))
    assert root.joinpath(member, 'A.bin') == fs.CompositePath(archive, PurePosixPath('Maps/A.bin'))


@pytest.mark.parametrize(
    'member',
    [PurePosixPath('/A'), PurePosixPath('a/../b'), PureWindowsPath('C:A'), PureWindowsPath('/A')],
)
def test_inner_paths_cannot_escape_their_layer(member: PurePath) -> None:
    root = fs.CompositePath(PurePosixPath('container'), member.with_segments())
    nested = fs.CompositePath(member.with_segments('nested'), PurePosixPath())
    with pytest.raises(ValueError):
        fs.CompositePath(PurePosixPath('container'), member)
    with pytest.raises(ValueError):
        _ = root / member
    with pytest.raises(ValueError):
        root.joinpath('dir', member, nested, 'file')
    with pytest.raises(ValueError):
        root.joinpath('dir', member, 'file')


def test_composition_preserves_literal_names_and_rejects_incompatible_bases() -> None:
    path = fs.CompositePath(PurePosixPath('pack'), PurePosixPath(r'Maps\A!.bin'))
    assert path.name == r'Maps\A!.bin'
    with pytest.raises(ValueError):
        _ = PureWindowsPath('D:/Mods') / path
    with pytest.raises(ValueError):
        _ = PurePosixPath('/base') / (PurePosixPath('/other') / path)
    with pytest.raises(ValueError):
        path.with_name('..')


def test_display_spelling_does_not_define_the_boundary() -> None:
    left = fs.CompositePath(PurePosixPath('a'), PurePosixPath('b!/c'))
    right = fs.CompositePath(PurePosixPath('a!/b'), PurePosixPath('c'))
    assert str(left) == str(right)
    assert left != right
    assert not left.is_relative_to(right)


def test_anonymous_zip_keeps_internal_relative_paths() -> None:
    with BytesIO() as data, ZipFile(data, 'w') as archive:
        root = fs.ZipFileSystem(archive).root
        path = root / 'Maps/A.bin'
        assert path.relative_to(root) == PurePosixPath('Maps/A.bin')
        assert not path.is_relative_to(Path('mods'))
        with pytest.raises(ValueError):
            path.relative_to(Path('mods'))
        with pytest.raises(ValueError):
            path.as_composite()


def test_composite_path_does_not_identify_the_selected_member_view(tmp_path: Path) -> None:
    source = tmp_path / 'example.data'
    with ZipFile(source, 'w') as archive:
        archive.writestr('A', b'first')
        archive.writestr('B', b'second')
    with ZipFile(source) as archive:
        first = fs.ZipFileSystem(archive, members={'alias': archive.getinfo('A')}).root / 'alias'
        second = fs.ZipFileSystem(archive, members={'alias': archive.getinfo('B')}).root / 'alias'
        assert first.read_bytes() != second.read_bytes()
        assert first != second
        assert first.as_composite() == second.as_composite()
        assert not first.is_relative_to(second)
        with pytest.raises(ValueError):
            first.relative_to(second)
