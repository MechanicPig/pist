import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import cast
from zipfile import BadZipFile, ZipFile
lazy from collections.abc import Generator, Iterator

import pytest

import berries.filesystem as fs
from berries.game import dialog
from berries.game.content import open_root


@pytest.mark.parametrize(
    ('filename', 'lang'),
    [('English.txt', 'en'), ('english.txt', 'en'), ('English.TXT', None), ('Unknown.txt', None)],
)
def test_lang_from_filename_matches_known_names(filename: str, lang: str | None) -> None:
    assert dialog.lang_from_filename(filename) == lang


def test_load_dir_rejects_unknown_mode_before_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mode = cast(dialog.LoadMode, 'unknown')
    empty = tmp_path / 'empty'
    empty.mkdir()
    failures: list[dialog.DialogReadError] = []
    for path in (empty, tmp_path / 'missing'):
        with pytest.raises(ValueError, match='Unknown Dialog load mode'):
            dialog.load_dir(path, mode=mode, on_error=failures.append)

    def reject_access(_: Path) -> bool:
        pytest.fail('An invalid mode must not touch the directory')

    monkeypatch.setattr(Path, 'is_dir', reject_access)
    with pytest.raises(ValueError, match='Unknown Dialog load mode'):
        dialog.load_dir(empty, mode=mode, on_error=failures.append)
    assert failures == []


@pytest.mark.parametrize('mode', ['raw', 'normalized'])
def test_merge_directories_before_resolving_references(
    tmp_path: Path, mode: dialog.LoadMode
) -> None:
    first = tmp_path / 'first'
    second = tmp_path / 'second'
    ignored = tmp_path / 'ignored'
    first.mkdir()
    second.mkdir()
    ignored.mkdir()
    (first / 'English.txt').write_text('BASE=First\nTITLE={+BASE}\n', encoding='utf-8')
    (second / 'english.txt').write_text('BASE= Second\nOTHER={+TITLE}\n', encoding='utf-8')
    (ignored / 'English.TXT').write_text('BASE=Ignored\n', encoding='utf-8')
    (second / 'Unknown.txt').write_text('BASE=Ignored\n', encoding='utf-8')
    (second / 'Japanese.txt').mkdir()
    with open_root(tmp_path) as root:
        result = dialog.merge(
            dialog.load_dir(root / name, mode=mode) for name in ('first', 'second', 'ignored')
        )
    entries = result['en']
    assert dict(entries) == {
        'base': ' Second' if mode == 'raw' else 'Second',
        'title': '{+BASE}',
        'other': '{+TITLE}',
    }
    if mode == 'raw':
        dialog.normalize_all(entries)
    dialog.resolve_all(entries)
    dialog.clean_all(entries)
    assert dict(entries) == {
        'base': 'Second',
        'title': 'Second',
        'other': 'Second',
    }


def test_load_dir_resolves_after_merging_files_for_one_language(tmp_path: Path) -> None:
    archive = tmp_path / 'Example.zip'
    with ZipFile(archive, 'w') as zip_file:
        zip_file.writestr('Dialog/English.txt', 'BASE=First\nTITLE={+BASE}\n')
        zip_file.writestr('Dialog/english.txt', 'base= Last{n}{break}\nALIAS={+TITLE}\n')
    with open_root(archive) as root:
        directory = root / 'Dialog'
        expected: tuple[tuple[dialog.LoadMode, str, str], ...] = (
            ('raw', ' Last{n}{break}', '{+BASE}'),
            ('normalized', 'Last{n}{break}', '{+BASE}'),
            ('resolved', 'Last{n}{break}', 'Last{n}{break}'),
            ('cleaned', 'Last\n\f', 'Last\n\f'),
        )
        for mode, base, title in expected:
            alias = '{+TITLE}' if mode in ('raw', 'normalized') else title
            assert dict(dialog.load_dir(directory, mode=mode)['en']) == {
                'base': base,
                'title': title,
                'alias': alias,
            }


def test_load_dir_raises_by_default_and_reports_errors_to_callback(tmp_path: Path) -> None:
    (tmp_path / 'English.txt').write_bytes(bytes((255,)))
    with open_root(tmp_path) as root:
        with pytest.raises(dialog.DialogReadError) as raised:
            dialog.load_dir(root)
        error = raised.value
        assert error.path == tmp_path / 'English.txt'
        assert isinstance(error.cause, UnicodeDecodeError)
        assert error.__cause__ is error.cause
        failures: list[dialog.DialogReadError] = []
        assert dialog.load_dir(root, on_error=failures.append) == {}
        assert len(failures) == 1

        def abort(error: dialog.DialogReadError) -> None:
            raise error

        with pytest.raises(dialog.DialogReadError):
            dialog.load_dir(root, on_error=abort)


@pytest.mark.parametrize('archive', (False, True))
def test_load_dir_keeps_successful_files_in_override_order(tmp_path: Path, archive: bool) -> None:
    files = {
        'first/English.txt': b'TITLE=First\nKEPT=Value\n',
        'bad/english.txt': b'TITLE=\xff',
        'bad/French.txt': b'TITLE={+TITLE}\n',
        'last/English.txt': b'TITLE=Last\n',
        'last/Japanese.txt': b'TITLE=Japanese\n',
    }
    if archive:
        source = tmp_path / 'example.zip'
        with ZipFile(source, 'w') as zip_file:
            for path, data in files.items():
                zip_file.writestr(path, data)
    else:
        source = tmp_path
        for path, data in files.items():
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    failures: list[dialog.DialogReadError] = []
    with open_root(source) as root:
        result = dialog.merge(
            dialog.load_dir(root / name, mode='raw', on_error=failures.append)
            for name in ('first', 'bad', 'last')
        )
    for entries in result.values():
        dialog.normalize_all(entries)
        dialog.resolve_all(entries)
        dialog.clean_all(entries)
    assert dict(result['en']) == {'title': 'Last', 'kept': 'Value'}
    assert dict(result['ja']) == {'title': 'Japanese'}
    assert result['fr']['title'] == '[XXX]'
    assert len(failures) == 1
    if archive:
        assert failures[0].path == fs.CompositePath(source, PurePosixPath('bad/english.txt'))
        source.unlink()
    else:
        assert failures[0].path == source / 'bad/english.txt'


def test_load_dir_encoding_is_explicit(tmp_path: Path) -> None:
    (tmp_path / 'English.txt').write_bytes(b'TITLE=Caf\xe9\n')
    with open_root(tmp_path) as root:
        result = dialog.load_dir(root, encoding='cp1252')
        assert result['en']['TITLE'] == 'Café'
        with pytest.raises(LookupError):
            dialog.load_dir(root, encoding='invalid-codec')


@pytest.mark.parametrize('failure', (RuntimeError, ValueError, KeyError))
def test_load_dir_callback_preserves_warnings_and_programming_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[Exception]
) -> None:
    filenames = ('English.txt', 'French.txt', 'Japanese.txt')
    for name in filenames:
        (tmp_path / name).touch()

    def entries(directory: Path) -> Generator[Path]:
        # The programming error must occur after the callback and warning.
        for name in filenames:
            yield directory / name

    def read(entry: Path) -> bytes:
        if entry.name == 'English.txt':
            raise PermissionError('Denied')
        if entry.name == 'French.txt':
            warnings.warn('Unrelated', UserWarning, stacklevel=2)
            return b'TITLE=French'
        raise failure('Programming error')

    monkeypatch.setattr(Path, 'iterdir', entries)
    monkeypatch.setattr(Path, 'read_bytes', read)
    failures: list[dialog.DialogReadError] = []
    with (
        open_root(tmp_path) as root,
        pytest.warns(UserWarning, match='Unrelated'),
        pytest.raises(failure, match='Programming error'),
    ):
        dialog.load_dir(root, on_error=failures.append)
    assert len(failures) == 1
    assert isinstance(failures[0].cause, PermissionError)


@pytest.mark.parametrize('archive', (False, True))
@pytest.mark.parametrize('dirname', ('Dialog', 'dialog', 'Custom'))
def test_load_dir_accepts_any_directory_name_and_preserves_error_policy(
    tmp_path: Path, archive: bool, dirname: str
) -> None:
    if archive:
        source = tmp_path / 'example.zip'
        with ZipFile(source, 'w') as zip_file:
            zip_file.writestr(f'{dirname}/English.txt', b'\xff')
            zip_file.writestr(f'{dirname}/French.txt', b'TITLE=Bonjour')
    else:
        directory = tmp_path / dirname
        directory.mkdir()
        (directory / 'English.txt').write_bytes(b'\xff')
        (directory / 'French.txt').write_bytes(b'TITLE=Bonjour')
        source = tmp_path
    with open_root(source) as root:
        directory_entry = root / dirname
        failures: list[dialog.DialogReadError] = []
        result = dialog.load_dir(directory_entry, on_error=failures.append)
        assert result['fr']['TITLE'] == 'Bonjour'
        assert set(result) == {'fr'}
        assert len(failures) == 1
        assert isinstance(failures[0].cause, UnicodeDecodeError)
        with pytest.raises(dialog.DialogReadError):
            dialog.load_dir(directory_entry)


def test_load_dir_missing_directory_and_file_argument(tmp_path: Path) -> None:
    root = tmp_path
    assert dialog.load_dir(root / 'Dialog') == {}
    (tmp_path / 'Dialog').write_text('TITLE=Not a directory', encoding='utf-8')
    with pytest.raises(NotADirectoryError):
        dialog.load_dir(root / 'Dialog')


def test_load_dir_enumeration_failure_preserves_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / 'English.txt').write_text('TITLE=Kept', encoding='utf-8')

    def entries(entry: Path) -> Generator[Path]:
        yield entry / 'English.txt'
        raise PermissionError('Cannot finish listing directory')

    monkeypatch.setattr(Path, 'iterdir', entries)
    failures: list[dialog.DialogReadError] = []
    result = dialog.load_dir(tmp_path, on_error=failures.append)
    assert result['en']['TITLE'] == 'Kept'
    assert len(failures) == 1
    error = failures[0]
    assert error.path == tmp_path
    assert isinstance(error.cause, PermissionError)
    with pytest.raises(dialog.DialogReadError):
        dialog.load_dir(tmp_path)


@dataclass(frozen=True)
class _MemoryPath:
    name: str
    contents: bytes | tuple[_MemoryPath, ...]

    def exists(self) -> bool:
        return True

    def is_dir(self) -> bool:
        return isinstance(self.contents, tuple)

    def is_file(self) -> bool:
        return isinstance(self.contents, bytes)

    def iterdir(self) -> Iterator[_MemoryPath]:
        if isinstance(self.contents, bytes):
            raise NotADirectoryError(self.name)
        return iter(self.contents)

    def read_bytes(self) -> bytes:
        if not isinstance(self.contents, bytes):
            raise IsADirectoryError(self.name)
        return self.contents


def test_load_dir_accepts_a_structural_reader_and_reports_relative_names() -> None:
    directory: fs.ReadablePath = _MemoryPath(
        'Dialog',
        (
            _MemoryPath('English.txt', b'TITLE=Hello'),
            _MemoryPath('French.txt', b'BAD=\xff'),
            _MemoryPath('Japanese.txt', ()),
            _MemoryPath('Spanish.TXT', b'TITLE=Ignored'),
        ),
    )
    failures: list[dialog.DialogReadError] = []
    result = dialog.load_dir(directory, on_error=failures.append)
    assert set(result) == {'en'}
    assert result['en']['TITLE'] == 'Hello'
    assert len(failures) == 1
    assert failures[0].path == PurePosixPath('Dialog/French.txt')
    assert isinstance(failures[0].cause, UnicodeDecodeError)


def test_readable_directory_failure_keeps_the_directory_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = PermissionError('Cannot query directory')
    failure.add_note('Reader is offline.')

    def deny(_path: _MemoryPath) -> bool:
        raise failure

    monkeypatch.setattr(_MemoryPath, 'is_dir', deny)
    failures: list[dialog.DialogReadError] = []
    directory = _MemoryPath('Dialog', ())
    assert dialog.load_dir(directory, on_error=failures.append) == {}
    assert len(failures) == 1
    assert failures[0].path == PurePosixPath('Dialog')
    assert failures[0].cause is failure
    assert str(failures[0]).endswith('Cannot query directory\nReader is offline.')


def test_anonymous_archive_keeps_missing_directory_and_diagnostic_semantics() -> None:
    with BytesIO() as buffer:
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('Pack/Dialog/English.txt', b'\xff')
        with ZipFile(buffer) as archive:
            root = fs.ZipFileSystem(archive).root
            assert dialog.load_dir(root / 'missing') == {}
            with pytest.raises(NotADirectoryError):
                dialog.load_dir(root / 'Pack/Dialog/English.txt')
            with pytest.raises(dialog.DialogReadError) as caught:
                dialog.load_dir(root / 'Pack/Dialog')
    assert caught.value.path == PurePosixPath('Pack/Dialog/English.txt')


def test_successful_load_skips_diagnostic_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_location(_path: fs.ReadablePath) -> None:
        pytest.fail('Successful reads should not compute diagnostic paths')

    monkeypatch.setattr(fs, 'location', unexpected_location)
    directory = _MemoryPath('Dialog', (_MemoryPath('English.txt', b'TITLE=Kept'),))
    assert dialog.load_dir(directory)['en']['TITLE'] == 'Kept'


def test_load_dir_preserves_zip_failure_and_reads_remaining_languages(tmp_path: Path) -> None:
    source = tmp_path / 'broken.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('Pack/Dialog/English.txt', b'TITLE=Before')
        archive.writestr('Pack/Dialog/French.txt', b'TITLE=Bonjour')
    # The stored payload no longer matches its CRC.
    source.write_bytes(source.read_bytes().replace(b'TITLE=Before', b'TITLE=Broken'))
    failures: list[dialog.DialogReadError] = []
    with open_root(source) as root:
        directory = root / 'Pack/Dialog'
        with pytest.raises(dialog.DialogReadError) as caught:
            dialog.load_dir(directory)
        assert isinstance(caught.value.cause, BadZipFile)
        assert caught.value.__cause__ is caught.value.cause
        result = dialog.load_dir(directory, on_error=failures.append)
    assert result['fr']['TITLE'] == 'Bonjour'
    assert 'en' not in result
    assert len(failures) == 1
    path = fs.CompositePath(source, PurePosixPath('Pack/Dialog/English.txt'))
    assert failures[0].path == caught.value.path == path
    assert str(path) in str(caught.value)
    assert isinstance(failures[0].cause, BadZipFile)
