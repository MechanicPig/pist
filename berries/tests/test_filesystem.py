from io import BytesIO
from pathlib import PurePath, PurePosixPath, PureWindowsPath
from zipfile import ZipFile, ZipInfo
lazy from pathlib import Path

import pytest

import berries.filesystem as fs


def test_location_preserves_known_layers_without_requiring_an_existing_member(
    tmp_path: Path,
) -> None:
    source = tmp_path / 'archive.data'
    assert fs.location(source) == PurePath(source)
    with ZipFile(source, 'w') as archive:
        root = fs.ZipFileSystem(archive).root
        assert fs.location(root) == fs.CompositePath(source, PurePosixPath())
        missing = fs.location(root / 'Pack/Missing.txt')
    assert missing == fs.CompositePath(source, PurePosixPath('Pack/Missing.txt'))

    with BytesIO() as buffer, ZipFile(buffer, 'w') as archive:
        root = fs.ZipFileSystem(archive).root
        assert fs.location(root) == PurePosixPath()
        assert fs.location(root / 'Pack/Missing.txt') == PurePosixPath('Pack/Missing.txt')


def test_open_fs_uses_a_native_directory_root(tmp_path: Path) -> None:
    (tmp_path / 'data').mkdir()
    (tmp_path / 'data' / 'Example.TXT').write_text('text', encoding='utf-8')

    with fs.open_fs(tmp_path) as filesystem:
        assert isinstance(filesystem, fs.DirFileSystem)
        assert filesystem.root == tmp_path
        assert list(filesystem.root.glob('Data/**/*.txt', case_sensitive=True)) == []
        matched = list(filesystem.root.glob('Data/**/*.txt', case_sensitive=False))
        assert [path.relative_to(filesystem.root).as_posix() for path in matched] == [
            'data/Example.TXT'
        ]
        assert matched[0].read_text(encoding='utf-8') == 'text'


def test_dir_filesystem_accepts_a_string_root(tmp_path: Path) -> None:
    source = str(tmp_path)
    filesystem = fs.DirFileSystem(source)
    assert filesystem.root == tmp_path
    assert repr(filesystem) == f'DirFileSystem({source!r})'


def test_open_fs_closes_zip_after_using_its_paths(tmp_path: Path) -> None:
    source = tmp_path / 'archive.data'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Data/Example.txt', b'one\r\ntwo\r')
        archive.writestr('Data/Other.bin', b'bytes')

    filesystem = fs.open_fs(source)
    assert isinstance(filesystem, fs.ZipFileSystem)
    assert repr(filesystem) == f'ZipFileSystem({str(source)!r})'
    with filesystem:
        entry = filesystem.root / 'Data/Example.txt'
        assert entry.read_text(encoding='utf-8') == 'one\ntwo\n'
        with entry.open(encoding='utf-8', newline='') as file:
            assert file.read() == 'one\r\ntwo\r'
        assert (filesystem.root / 'Data/Other.bin').read_bytes() == b'bytes'

    with pytest.raises(ValueError):
        entry.read_bytes()
    source.unlink()


def test_zip_filesystem_owns_an_archive_opened_from_a_path(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Readme.txt', b'text')

    with pytest.raises(RuntimeError, match='stop reading'), fs.ZipFileSystem(source) as filesystem:
        raise RuntimeError('stop reading')

    with pytest.raises(ValueError):
        (filesystem.root / 'Readme.txt').read_bytes()
    filesystem.close()
    source.unlink()


@pytest.mark.parametrize('in_memory', (False, True))
def test_zip_filesystem_borrows_a_supplied_archive(tmp_path: Path, in_memory: bool) -> None:
    with BytesIO() as buffer:
        source = buffer if in_memory else tmp_path / 'mod.zip'
        with ZipFile(source, 'w') as archive:
            archive.writestr('Readme.txt', b'text')

        with ZipFile(source) as archive:
            with fs.ZipFileSystem(archive) as filesystem:
                assert repr(filesystem) == f'ZipFileSystem({archive!r})'
                assert (filesystem.root / 'Readme.txt').read_bytes() == b'text'
            assert archive.read('Readme.txt') == b'text'


def test_zip_path_value_semantics(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Maps/A.bin', b'map')

    with ZipFile(source) as archive:
        filesystem = fs.ZipFileSystem(archive)
        root = filesystem.root
        path = root / 'Maps' / 'A.bin'
        assert root == filesystem.root
        assert {path} == set(root.glob('Maps/*.bin'))
        assert path != root / 'maps/a.bin'
        assert path != fs.ZipFileSystem(archive, members={}).root / 'Maps/A.bin'
        assert path.__eq__(path.at) is NotImplemented
        assert path == fs.ZipPath(filesystem, './Maps/A.bin')
        assert str(root) == '.'
        assert str(path) == 'Maps/A.bin'
        assert repr(root) == f'ZipPath({filesystem!r})'
        assert repr(path) == f"ZipPath({filesystem!r}, 'Maps/A.bin')"


@pytest.mark.parametrize('case_sensitive', (None, True, False))
def test_zip_glob_preserves_paths_and_case_aliases(
    tmp_path: Path, case_sensitive: bool | None
) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        for name in ('Maps/A.bin', 'Maps/B/A.BIN', 'Maps/B/a.bin', 'maps/B/a.bin', 'Maps/C.bin/'):
            archive.writestr(name, b'data')

    with ZipFile(source) as archive:
        root = fs.ZipFileSystem(archive).root
        expected = {'Maps/A.bin', 'Maps/B/a.bin', 'Maps/C.bin'}
        if case_sensitive is False:
            expected.update(('Maps/B/A.BIN', 'maps/B/a.bin'))
        assert {
            path.at.as_posix() for path in root.glob('Maps/**/*.bin', case_sensitive=case_sensitive)
        } == expected
        assert {path.at.as_posix() for path in (root / 'Maps').glob('**/*.bin/')} == {'Maps/C.bin'}
        assert {path.name for path in (root / 'Maps').glob('*')} == {'A.bin', 'B', 'C.bin'}


def test_zip_glob_matches_implicit_directories_and_same_named_file(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Maps/Pack.bin', b'outer')
        archive.writestr('Maps/Pack.bin/Inner.bin', b'inner')
        archive.writestr('Maps/Pack.bin/.hidden', b'hidden')

    with ZipFile(source) as archive:
        root = fs.ZipFileSystem(archive).root
        matches = list(root.glob('Maps/*.bin/'))
        assert [entry.at.as_posix() for entry in matches] == ['Maps/Pack.bin']
        assert matches[0].is_file()
        assert matches[0].is_dir()
        assert matches[0].read_bytes() == b'outer'
        assert {path.name for path in matches[0].glob('*')} == {'.hidden', 'Inner.bin'}
        assert [path.name for path in (root / 'Maps').iterdir()] == ['Pack.bin']


def test_zip_glob_reads_the_trailing_slash_from_a_pathlike_pattern(tmp_path: Path) -> None:
    class Pattern:
        def __fspath__(self) -> str:
            return '*.bin/'

    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('File.bin', b'file')
        archive.writestr('Folder.bin/Child.txt', b'child')

    with fs.ZipFileSystem(source) as filesystem:
        assert [path.name for path in filesystem.root.glob(Pattern())] == ['Folder.bin']


def test_zip_filesystem_accepts_an_external_member_mapping(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        info = ZipInfo('placeholder')
        info.filename = r'Data\Raw.txt'
        archive.writestr(info, b'raw')
        archive.writestr('../Outside.txt', b'outside')
        archive.writestr('.Hidden.txt', b'hidden')
        with pytest.warns(UserWarning, match='Duplicate name'):
            archive.writestr('.Hidden.txt', b'newer')

    with ZipFile(source) as archive:
        raw, outside, first_hidden, _ = archive.infolist()
        filesystem = fs.ZipFileSystem(archive)
        newest = filesystem.root / '.Hidden.txt'
        assert newest.is_file()
        assert newest.read_bytes() == b'newer'
        assert '_index' not in vars(filesystem)
        first = fs.ZipFileSystem(archive, keep_last=False)
        assert repr(first) == f'ZipFileSystem({archive!r}, keep_last=False)'
        assert (first.root / '.Hidden.txt').read_bytes() == b'hidden'
        assert '_index' not in vars(first)

        assert (
            fs.find_exact_child(filesystem.root, r'Data\Raw.txt')
            == filesystem.root / r'Data\Raw.txt'
        )
        assert (filesystem.root / r'Data\Raw.txt').read_bytes() == b'raw'
        assert '_index' in vars(filesystem)
        assert newest.read_bytes() == b'newer'
        assert not (filesystem.root / 'Data/Raw.txt').exists()
        assert '../Outside.txt' == outside.orig_filename
        assert {path.name for path in filesystem.root.iterdir()} == {'.Hidden.txt', r'Data\Raw.txt'}

        members = {'Data/Raw.txt': raw, '.Hidden.txt': first_hidden}
        view = fs.ZipFileSystem(archive, members=members)
        assert repr(view) == f'ZipFileSystem({archive!r}, members={members!r})'
        assert (view.root / 'Data/Raw.txt').read_bytes() == b'raw'
        assert (view.root / '.Hidden.txt').read_bytes() == b'hidden'

        empty = fs.ZipFileSystem(archive, keep_last=False, members={})
        assert repr(empty) == f'ZipFileSystem({archive!r}, keep_last=False, members={{}})'


@pytest.mark.parametrize('keep_last', [True, False])
@pytest.mark.parametrize('normalize_seps', [True, False])
def test_zip_member_selection_agrees_before_and_after_indexing(
    tmp_path: Path, keep_last: bool, normalize_seps: bool
) -> None:
    path = tmp_path / 'mixed.zip'
    name = 'Data/File.txt'
    alternate = r'Data\File.txt'
    with ZipFile(path, 'w') as archive:
        for raw, value in [(alternate, b'first'), ('middle', b'middle'), (name, b'exact')]:
            info = ZipInfo('placeholder')
            info.filename = raw
            archive.writestr(info, value)
        last = ZipInfo('placeholder')
        last.filename = alternate
        with pytest.warns(UserWarning, match='Duplicate name'):
            archive.writestr(last, b'last')

    with fs.ZipFileSystem(path, keep_last=keep_last, normalize_seps=normalize_seps) as view:
        assert ('normalize_seps=True' in repr(view)) == normalize_seps
        entry = view.root / name
        expected = (b'last' if keep_last else b'first') if normalize_seps else b'exact'
        assert entry.read_bytes() == expected
        info = entry.zip_info
        assert '_index' not in vars(view)
        assert list(view.members) == (
            [name, 'middle'] if normalize_seps else [alternate, 'middle', name]
        )
        assert view.members[name] is info
        assert entry.read_bytes() == expected
        assert (view.root / alternate).is_file() == (not normalize_seps)


def test_zip_views_share_archive_but_filter_drive_prefixes_independently(tmp_path: Path) -> None:
    path = tmp_path / 'names.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('C:relative.txt', b'file')
        archive.writestr('z:/absolute.txt', b'file')
        archive.writestr('1:other.txt', b'file')
        archive.writestr('../outside', b'ignored')
    with ZipFile(path) as archive:
        raw = fs.ZipFileSystem(archive)
        filtered = fs.ZipFileSystem(archive, reject_drive_prefix=True)
        assert (raw.root / 'C:relative.txt').read_bytes() == b'file'
        assert not (filtered.root / 'C:relative.txt').is_file()
        assert filtered.invalid_paths == ('C:relative.txt', 'z:/absolute.txt', '../outside')
        assert list(filtered.members) == ['1:other.txt']
        assert raw.invalid_paths == ('../outside',)
        assert 'z:/absolute.txt' in raw.members


def test_zip_member_aliases_are_snapshot_inputs_to_the_configured_view(tmp_path: Path) -> None:
    path = tmp_path / 'alias.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('original', b'first')
        archive.writestr('other', b'second')
    with ZipFile(path) as archive:
        first, second = archive.infolist()
        aliases = {'a/b': first, r'a\b': second, 'c:alias': first, 'folder\\': second}
        view = fs.ZipFileSystem(
            archive,
            members=aliases,
            keep_last=False,
            normalize_seps=True,
            reject_drive_prefix=True,
        )
        aliases.clear()
        assert view.invalid_paths == ('c:alias',)
        assert view.members == {'a/b': second, 'folder/': second}
        assert (view.root / 'folder').is_dir()
        assert (view.root / 'a/b').read_bytes() == b'second'
        assert not (view.root / 'original').exists()


def test_zip_path_reports_nonfile_lookups(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Data/Example.txt', b'text')

    with ZipFile(source) as archive:
        root = fs.ZipFileSystem(archive).root
        with pytest.raises(IsADirectoryError):
            (root / 'Data').open()
        with pytest.raises(FileNotFoundError):
            (root / 'missing').open()
        with pytest.raises(NotADirectoryError):
            list((root / 'Data/Example.txt').iterdir())
        with pytest.raises(ValueError):
            list(root.glob('../*.txt'))


def test_zip_relative_to_uses_the_view_and_preserves_member_spelling(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Maps/Pack/A.bin', b'map')
    with ZipFile(source) as archive:
        root = fs.ZipFileSystem(archive).root
        path = root / 'Maps/Pack/A.bin'
        assert path.relative_to(root) == PurePosixPath('Maps/Pack/A.bin')
        assert path.relative_to(root / 'Maps') == PurePosixPath('Pack/A.bin')
        assert path.relative_to(path) == PurePosixPath()
        with pytest.raises(ValueError):
            path.relative_to(root / 'maps')
        with pytest.raises(ValueError):
            path.relative_to(fs.ZipFileSystem(archive).root)
        assert root.exists() and not root.is_file()
        assert path.read_bytes() == b'map'
        assert '_index' not in vars(root.fs)


def test_zip_glob_accepts_windows_path_segments(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Maps/Pack/A.bin', b'map')
    with fs.ZipFileSystem(source) as filesystem:
        member = PureWindowsPath('Maps/Pack/A.bin')
        assert list(filesystem.root.glob(member)) == [filesystem.root / member]
        assert list(filesystem.root.glob(PureWindowsPath('Maps/**/*.bin'))) == [
            filesystem.root / member
        ]
        assert not list(filesystem.root.glob(r'Maps\Pack\A.bin'))


def test_zip_walk_edits_only_control_the_current_descent(tmp_path: Path) -> None:
    source = tmp_path / 'mod.zip'
    with ZipFile(source, 'w') as archive:
        for name in ('Maps/A/1.bin', 'Maps/B/2.bin', 'Maps/C/', 'Maps/D.bin'):
            archive.writestr(name, b'')
    with fs.ZipFileSystem(source) as filesystem:
        maps = filesystem.root / 'Maps'
        walk = maps.walk()
        _, dirs, files = next(walk)
        dirs[:] = ['C', 'A']
        files.clear()
        assert [path.name for path, _, _ in walk] == ['C', 'A']
        assert next(maps.walk()) == (maps, ['A', 'B', 'C'], ['D.bin'])
        assert [name for _, _, files in filesystem.root.walk() for name in files] == [
            'D.bin',
            '1.bin',
            '2.bin',
        ]
        assert next(maps.walk()) == (maps, ['A', 'B', 'C'], ['D.bin'])


def test_zip_walk_handles_deep_directories(tmp_path: Path) -> None:
    source = tmp_path / 'deep.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('a/' * 1100 + 'map.bin', b'')
    with fs.ZipFileSystem(source) as filesystem:
        assert [name for _, _, files in filesystem.root.walk() for name in files] == ['map.bin']


def test_exact_child_matches_a_single_stored_name_in_each_backend(tmp_path: Path) -> None:
    source = tmp_path / 'example.zip'
    (tmp_path / 'Data').mkdir()
    with ZipFile(source, 'w') as archive:
        archive.writestr('Data/Child.txt', b'')

    for path in (tmp_path, source):
        with fs.open_fs(path) as filesystem:
            root = filesystem.root
            assert fs.find_exact_child(root, 'Data') == root / 'Data'
            assert fs.find_exact_child(root, 'data') is None
            assert fs.find_exact_child(root, 'Child.txt') is None
            for name in ('', '.', '..', 'Data/Child.txt'):
                with pytest.raises(ValueError):
                    fs.find_exact_child(root, name)
