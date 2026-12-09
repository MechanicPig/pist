import warnings
from collections.abc import Generator
from pathlib import Path
from typing import cast
from zipfile import ZipFile

import pytest

from berries.game import dialog
from berries.game.content import DirContentEntry, ZipContentEntry


def test_load_dir_rejects_unknown_mode_before_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mode = cast(dialog.LoadMode, 'unknown')
    empty = tmp_path / 'empty'
    empty.mkdir()
    failures: list[dialog.DialogReadError] = []
    for path in (empty, tmp_path / 'missing'):
        with pytest.raises(ValueError, match='Unknown Dialog load mode'):
            dialog.load_dir(DirContentEntry(path), mode=mode, on_error=failures.append)

    def reject_access(_: DirContentEntry) -> bool:
        pytest.fail('An invalid mode must not touch the directory')

    monkeypatch.setattr(DirContentEntry, 'is_dir', reject_access)
    with pytest.raises(ValueError, match='Unknown Dialog load mode'):
        dialog.load_dir(DirContentEntry(empty), mode=mode, on_error=failures.append)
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
    with DirContentEntry(tmp_path) as root:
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
    with ZipContentEntry(archive) as root:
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
    with DirContentEntry(tmp_path) as root:
        with pytest.raises(dialog.DialogReadError) as raised:
            dialog.load_dir(root)
        error = raised.value
        assert error.root == tmp_path
        assert error.file_path.as_posix() == 'English.txt'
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
        root = ZipContentEntry(source)
    else:
        source = tmp_path
        for path, data in files.items():
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        root = DirContentEntry(source)
    failures: list[dialog.DialogReadError] = []
    with root:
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
    assert {failure.file_path.as_posix() for failure in failures} == {
        'bad/english.txt',
    }
    assert all(failure.root == source for failure in failures)
    if archive:
        source.unlink()


def test_load_dir_encoding_is_explicit(tmp_path: Path) -> None:
    (tmp_path / 'English.txt').write_bytes(b'TITLE=Caf\xe9\n')
    with DirContentEntry(tmp_path) as root:
        result = dialog.load_dir(root, encoding='cp1252')
        assert result['en']['TITLE'] == 'Café'
        with pytest.raises(LookupError):
            dialog.load_dir(root, encoding='invalid-codec')


@pytest.mark.parametrize('failure', (RuntimeError, ValueError))
def test_load_dir_callback_preserves_warnings_and_programming_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: type[Exception]
) -> None:
    filenames = ('English.txt', 'French.txt', 'Japanese.txt')
    for name in filenames:
        (tmp_path / name).touch()

    def entries(directory: DirContentEntry) -> Generator[DirContentEntry]:
        # The programming error must occur after the callback and warning.
        for name in filenames:
            yield directory / name

    def read(entry: DirContentEntry) -> bytes:
        if entry.name == 'English.txt':
            raise PermissionError('Denied')
        if entry.name == 'French.txt':
            warnings.warn('Unrelated', UserWarning, stacklevel=2)
            return b'TITLE=French'
        raise failure('Programming error')

    monkeypatch.setattr(DirContentEntry, 'iterdir', entries)
    monkeypatch.setattr(DirContentEntry, 'read_bytes', read)
    failures: list[dialog.DialogReadError] = []
    with (
        DirContentEntry(tmp_path) as root,
        pytest.warns(UserWarning, match='Unrelated'),
        pytest.raises(failure, match='Programming error'),
    ):
        dialog.load_dir(root, on_error=failures.append)
    assert len(failures) == 1
    assert isinstance(failures[0].cause, PermissionError)


@pytest.mark.parametrize('archive', (False, True))
@pytest.mark.parametrize('dirname', ('Dialog', 'dialog', 'Custom'))
def test_load_dir_strict_checks_name_independently_of_error_policy(
    tmp_path: Path, archive: bool, dirname: str
) -> None:
    if archive:
        source = tmp_path / 'example.zip'
        with ZipFile(source, 'w') as zip_file:
            zip_file.writestr(f'{dirname}/English.txt', b'\xff')
        root = ZipContentEntry(source)
    else:
        directory = tmp_path / dirname
        directory.mkdir()
        (directory / 'English.txt').write_bytes(b'\xff')
        root = DirContentEntry(tmp_path)
    with root:
        directory_entry = root / dirname
        failures: list[dialog.DialogReadError] = []
        assert dialog.load_dir(directory_entry, on_error=failures.append) == {}
        assert len(failures) == 1
        if dirname != 'Dialog':
            with pytest.raises(ValueError, match='Expected a directory named'):
                dialog.load_dir(directory_entry, strict=True)
        else:
            assert dialog.load_dir(directory_entry, strict=True, on_error=failures.append) == {}
        with pytest.raises(dialog.DialogReadError):
            dialog.load_dir(directory_entry)


def test_load_dir_missing_directory_and_file_argument(tmp_path: Path) -> None:
    root = DirContentEntry(tmp_path)
    assert dialog.load_dir(root / 'Dialog', strict=True) == {}
    (tmp_path / 'Dialog').write_text('TITLE=Not a directory', encoding='utf-8')
    with pytest.raises(NotADirectoryError):
        dialog.load_dir(root / 'Dialog', strict=True)


def test_load_dir_enumeration_failure_preserves_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / 'English.txt').write_text('TITLE=Kept', encoding='utf-8')

    def entries(entry: DirContentEntry) -> Generator[DirContentEntry]:
        yield entry / 'English.txt'
        raise PermissionError('Cannot finish listing directory')

    monkeypatch.setattr(DirContentEntry, 'iterdir', entries)
    failures: list[dialog.DialogReadError] = []
    result = dialog.load_dir(DirContentEntry(tmp_path), on_error=failures.append)
    assert result['en']['TITLE'] == 'Kept'
    assert len(failures) == 1
    error = failures[0]
    assert error.root == tmp_path
    assert not error.file_path.parts
    assert isinstance(error.cause, PermissionError)
    with pytest.raises(dialog.DialogReadError):
        dialog.load_dir(DirContentEntry(tmp_path))
