from pathlib import Path, PurePath, PurePosixPath
from typing import Literal, cast
from zipfile import ZipFile, ZipInfo
lazy from collections.abc import Iterator

import pytest
from pydantic import BaseModel

import berries.filesystem as fs
from berries.game.content import (
    ContentPath,
    find_exact_child,
    open_root,
    open_zip_root,
)


class _ContentPathModel(BaseModel):
    path: ContentPath


def test_parent_of_nested_map_path() -> None:
    assert ContentPath('Maps/Author/Pack/Map.bin').parent == ContentPath('Maps/Author/Pack')


def test_content_path_normalizes_everest_seps_without_folding_case() -> None:
    path = ContentPath(r'Maps\Example\Map.bin')

    assert path == ContentPath('Maps/Example/Map.bin')
    assert path.parts == ('Maps', 'Example', 'Map.bin')
    assert path.parent == ContentPath('Maps/Example')
    assert path.name == 'Map.bin'
    assert path.stem == 'Map'
    assert path.suffix == '.bin'
    assert path != ContentPath('maps/Example/Map.bin')


@pytest.mark.parametrize(
    'value',
    [
        '/Maps/Test.bin',
        'Maps//Test.bin',
        'Maps/../Test.bin',
        r'C:\Maps\Test.bin',
        'C:/Maps/Test.bin',
        'C:Maps/Test.bin',
    ],
)
def test_content_path_rejects_noncanonical_paths(value: str) -> None:
    with pytest.raises(ValueError):
        ContentPath(value)


def test_content_path_validates_and_serializes_as_a_string() -> None:
    model = _ContentPathModel.model_validate({'path': r'Maps\Example.bin'})

    assert isinstance(model.path, ContentPath)
    assert model.model_dump(mode='json') == {'path': 'Maps/Example.bin'}


def test_game_content_opens_its_directory_as_a_content_tree(tmp_path: Path) -> None:
    content_dir = tmp_path / 'Content'
    map_path = content_dir / 'Maps' / 'Example.bin'
    map_path.parent.mkdir(parents=True)
    map_path.write_bytes(b'map')

    with open_root(content_dir) as root:
        assert isinstance(root, Path)
        assert find_exact_child(root, 'Maps') == content_dir / 'Maps'
        with pytest.raises(ValueError):
            find_exact_child(root, r'Maps\Example.bin')
        map_entry = root.joinpath('Maps/Example.bin')
        assert map_entry == map_path
        relative = map_entry.relative_to(root)
        assert isinstance(relative, PurePath)
        assert not isinstance(relative, ContentPath)
        assert ContentPath(relative) == ContentPath('Maps/Example.bin')
        assert map_entry.read_bytes() == b'map'


def test_content_zip_view_exposes_selected_members_and_skipped_raw_paths(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        info = ZipInfo('placeholder')
        info.filename = r'Maps\Pack\A.bin'
        archive.writestr(info, b'map')
        archive.writestr('Maps/./Skipped.bin', b'ignored')
        archive.writestr('Maps/Pack//Skipped.bin', b'ignored')
        archive.writestr('D:/Maps/Skipped.bin', b'ignored')
        nul_member = ZipInfo('placeholder')
        nul_member.filename = 'Maps/Invalid\0.bin'
        archive.writestr(nul_member, b'ignored')

    with ZipFile(archive_path) as archive, open_zip_root(archive) as root:
        assert (root / 'Maps/Pack/A.bin').read_bytes() == b'map'
        info = root.fs.members['Maps/Pack/A.bin']
        assert info.orig_filename == r'Maps\Pack\A.bin'
        assert archive.read(info) == b'map'
        with archive.open(info) as stream:
            assert stream.read() == b'map'
        assert root.fs.invalid_paths == (
            'Maps/./Skipped.bin',
            'Maps/Pack//Skipped.bin',
            'D:/Maps/Skipped.bin',
            'Maps/Invalid\0.bin',
        )
        with pytest.raises(KeyError):
            root.fs.members['Maps/Pack/Skipped.bin']


def test_zip_root_closes_owned_archive_and_borrows_supplied_archive_on_error(
    tmp_path: Path,
) -> None:
    path = tmp_path / 'mod.zip'
    with ZipFile(path, 'w') as archive:
        archive.writestr('example', b'bytes')
    with pytest.raises(PermissionError), open_zip_root(path) as owned:
        raise PermissionError
    assert owned.fs.archive.fp is None

    with ZipFile(path) as borrowed:
        with pytest.raises(PermissionError), open_zip_root(borrowed) as root:
            raise PermissionError
        assert root.fs.archive is borrowed
        assert borrowed.read('example') == b'bytes'


def test_open_root_closes_only_its_archive(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('Maps/A.bin', b'first')
        archive.writestr('Maps/B.bin', b'second')

    with open_root(archive_path) as root:
        with (root / 'Maps/A.bin').open('rb') as stream:
            assert stream.read() == b'first'
        with open_root(archive_path) as other:
            assert (other / 'Maps/B.bin').read_bytes() == b'second'
        with pytest.raises(ValueError):
            (other / 'Maps/B.bin').read_bytes()
        assert (root / 'Maps/B.bin').read_bytes() == b'second'


def test_zip_root_reports_file_open_errors(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('Maps/Explicit/', b'')
        archive.writestr('Maps/Inferred/map.bin', b'map')

    with open_root(archive_path) as root:
        for directory in (root, root / 'Maps/Explicit', root / 'Maps/Inferred'):
            with pytest.raises(IsADirectoryError):
                directory.open()
        with pytest.raises(FileNotFoundError):
            (root / 'Maps/Missing.bin').open()


@pytest.mark.parametrize('source', ('directory', 'zip'))
def test_content_open_supports_path_read_modes(tmp_path: Path, source: str) -> None:
    data = b'one\r\ntwo\rthree\n'
    file_path = tmp_path / 'English.txt'
    file_path.write_bytes(data)
    if source == 'zip':
        root_path = tmp_path / 'mod.zip'
        with ZipFile(root_path, 'w') as archive:
            archive.writestr('English.txt', data)
    else:
        root_path = tmp_path

    with open_root(root_path) as root:
        entry = root / 'English.txt'
        with entry.open() as file:
            assert file.read() == 'one\ntwo\nthree\n'
        with entry.open('tr', 32, 'utf-8', 'strict', '') as file:
            assert file.read() == data.decode()
        with entry.open(mode='br', buffering=32) as file:
            assert file.read() == data
        with entry.open('rb', 0) as file:
            assert file.read() == data
        with pytest.raises(ValueError):
            entry.open(buffering=0)
        if isinstance(entry, fs.ZipPath):
            with pytest.raises(ValueError):
                entry.open(cast(Literal['r'], 'w'))
        assert entry.read_bytes() == data


def test_zip_root_infers_directories_and_sorts_their_children(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('Maps/Zebra/Map.bin', b'')
        archive.writestr('Maps/Alpha/Map.bin', b'')
        archive.writestr('Dialog/English.txt', b'')

    with open_root(archive_path) as root:
        assert isinstance(root, fs.ZipPath)
        assert isinstance(root.fs.archive, ZipFile)
        assert root.fs.archive.filename is not None
        assert Path(root.fs.archive.filename) == archive_path
        maps = root.joinpath('Maps')

        assert ContentPath(root.at) == ContentPath()
        assert isinstance(maps.at, PurePosixPath)
        assert not isinstance(maps.at, ContentPath)
        assert ContentPath(maps.at) == ContentPath('Maps')
        assert [path.at.as_posix() for path in root.iterdir()] == ['Dialog', 'Maps']
        assert maps.exists()
        assert maps.is_dir()
        assert [path.at.as_posix() for path in maps.iterdir()] == [
            'Maps/Alpha',
            'Maps/Zebra',
        ]
        assert [
            (directory.at.as_posix(), dirnames, filenames)
            for directory, dirnames, filenames in maps.walk()
        ] == [
            ('Maps', ['Alpha', 'Zebra'], []),
            ('Maps/Alpha', [], ['Map.bin']),
            ('Maps/Zebra', [], ['Map.bin']),
        ]
        assert [
            (directory / filename).at.as_posix()
            for directory, _, filenames in maps.walk()
            for filename in filenames
        ] == [
            'Maps/Alpha/Map.bin',
            'Maps/Zebra/Map.bin',
        ]


def test_zip_root_reads_root_file(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('everest.yaml', '- Name: Example\n')

    with open_root(archive_path) as root:
        manifest = root.joinpath('everest.yaml')

        assert manifest.exists()
        assert manifest.is_file()
        assert manifest.read_text() == '- Name: Example\n'


@pytest.mark.parametrize('walk_first', (False, True))
@pytest.mark.parametrize(
    ('explicit_dir', 'nested_file'), [(False, True), (True, True), (True, False)]
)
def test_zip_file_and_directory_with_the_same_name_are_both_visible(
    tmp_path: Path, walk_first: bool, explicit_dir: bool, nested_file: bool
) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('Maps/Pack.bin', b'outer-map')
        if explicit_dir:
            archive.writestr('Maps/Pack.bin/', b'')
        if nested_file:
            archive.writestr('Maps/Pack.bin/A.bin', b'inner-map')
    with open_root(archive_path) as root:
        assert isinstance(root, fs.ZipPath)
        maps = root / 'Maps'
        if walk_first:
            list(maps.walk())
        else:
            list(maps.iterdir())
        entries = list(maps.iterdir())
        assert [entry.at.as_posix() for entry in entries] == ['Maps/Pack.bin']
        entry = entries[0]
        assert entry.exists() and entry.is_file() and entry.is_dir()
        assert entry.read_bytes() == b'outer-map'
        expected = [
            ('Maps', ['Pack.bin'], ['Pack.bin']),
            ('Maps/Pack.bin', [], ['A.bin'] if nested_file else []),
        ]
        for _ in range(2):
            assert [
                (directory.at.as_posix(), dirs, files) for directory, dirs, files in maps.walk()
            ] == expected
        if nested_file:
            assert (entry / 'A.bin').read_bytes() == b'inner-map'


@pytest.mark.parametrize('sep', ('/', '\\'))
@pytest.mark.parametrize(
    ('names', 'expected'),
    [
        (['Maps/Pack/A.bin', 'Maps/Pack/A.bin'], b'first'),
        ([r'Maps\Pack\A.bin', 'Maps/Pack/A.bin'], b'last'),
        (['Maps/Pack/A.bin', r'Maps\Pack\A.bin'], b'last'),
        ([r'Maps\Pack\A.bin', 'Maps/Pack/A.bin', r'Maps\Pack\A.bin'], b'first'),
    ],
)
def test_zip_original_entry_index_is_independent_of_platform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sep: str,
    names: list[str],
    expected: bytes,
) -> None:
    archive_path = tmp_path / 'raw.zip'
    with ZipFile(archive_path, 'w') as archive:
        for i, name in enumerate(names):
            info = ZipInfo('placeholder')
            info.filename = name
            if name in names[:i]:
                with pytest.warns(UserWarning, match='Duplicate name'):
                    archive.writestr(info, b'first' if i == 0 else b'last')
            else:
                archive.writestr(info, b'first' if i == 0 else b'last')
    monkeypatch.setattr('zipfile.os.sep', sep)
    with ZipFile(archive_path) as archive, open_zip_root(archive) as root:
        entry = root / 'Maps/Pack/A.bin'
        assert entry.exists() and entry.is_file()
        assert entry.read_bytes() == expected
        info = entry.zip_info
        assert info.orig_filename == names[-1]
        assert '_index' not in vars(root.fs)

        assert [path.at for path in (root / 'Maps/Pack').iterdir()] == [entry.at]
        assert root.fs.members[entry.at.as_posix()] is info
        assert entry.read_bytes() == expected


def test_zip_root_checks_missing_file_from_flat_index(tmp_path: Path) -> None:
    archive_path = tmp_path / 'mod.zip'
    with ZipFile(archive_path, 'w') as archive:
        archive.writestr('Maps/Example.bin', b'')

    with open_root(archive_path) as root:
        assert not root.joinpath('missing.txt').is_file()


@pytest.mark.parametrize('branch_count', [4, 32])
def test_zip_walk_bounds_member_visits_and_reuses_cached_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, branch_count: int
) -> None:
    archive_path = tmp_path / 'mod.zip'
    paths = [f'Maps/Branch{i:02d}/a/b/c/d/e/f/Map.bin' for i in range(branch_count)]
    with ZipFile(archive_path, 'w') as archive:
        for path in paths:
            archive.writestr(path, b'')
    visits = 0
    descendants = fs.zip_fs._MemberIndex.below  # noqa: SLF001

    def counted_descendants(index: fs.zip_fs._MemberIndex, path: str) -> Iterator[str]:
        nonlocal visits
        for value in descendants(index, path):
            visits += 1
            yield value

    monkeypatch.setattr(
        fs.zip_fs._MemberIndex,  # noqa: SLF001
        'below',
        counted_descendants,
    )

    with open_root(archive_path) as root:
        assert isinstance(root, fs.ZipPath)
        infolist = root.fs.archive.infolist

        def counted_infolist() -> list[ZipInfo]:
            nonlocal visits
            infos = infolist()
            visits += len(infos)
            return infos

        monkeypatch.setattr(root.fs.archive, 'infolist', counted_infolist)
        first_walk = [(directory.at, dirs, files) for directory, dirs, files in root.walk()]
        assert [
            (directory / filename).as_posix()
            for directory, _, filenames in first_walk
            for filename in filenames
        ] == paths
        # Count expensive member enumeration, not calls to cached lookup methods.
        assert visits <= 3 * len(paths)
        first_visits = visits
        second_walk = [(directory.at, dirs, files) for directory, dirs, files in root.walk()]
        assert next((root / 'Maps/Branch00').walk())[1] == ['a']
        assert visits == first_visits

    assert second_walk == first_walk
