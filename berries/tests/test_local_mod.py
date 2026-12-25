from zipfile import ZipFile
lazy from pathlib import Path

import pytest

import berries.filesystem as fs
from berries import GameInstallation, Localizer, LocalMod
from berries.game import content, dialog
from berries.game.content import BadContentEntry, BadZipContentEntry
from berries.game.mods import ModScanner
from berries.game.mods.local import parse_collab_id
lazy from berries.types import StrPath


def test_parse_collab_id_without_a_mod(caplog: pytest.LogCaptureFixture) -> None:
    warnings: list[str] = []
    assert parse_collab_id('  Pack\n') == 'Pack'
    assert parse_collab_id(' One\nTwo\n', on_warning=warnings.append) == 'One\nTwo'
    assert warnings == ['multiline']
    assert not caplog.records
    assert parse_collab_id(' \t') is None
    assert caplog.messages == ['empty Collab ID']


@pytest.fixture
def archives(monkeypatch: pytest.MonkeyPatch) -> list[ZipFile]:
    opened: list[ZipFile] = []
    open_fs = content.open_fs

    def track(path: StrPath) -> fs.FileSystem:
        filesystem = open_fs(path)
        if isinstance(filesystem, fs.ZipFileSystem):
            opened.append(filesystem.archive)
        return filesystem

    monkeypatch.setattr(content, 'open_fs', track)
    return opened


def test_local_sources_keep_path_identity(tmp_path: Path) -> None:
    path = tmp_path / 'Example.zip'
    mod = LocalMod(str(path))
    assert mod.path == path
    assert len({mod, LocalMod(path), LocalMod(tmp_path / 'Other.zip')}) == 2

    game = GameInstallation(tmp_path)
    assert game.vanilla.path == tmp_path / 'Content'
    assert game.vanilla is game.vanilla
    other = GameInstallation(tmp_path)
    assert other != game
    assert other.vanilla != game.vanilla


def test_vanilla_catalogs_own_their_dialog_caches(tmp_path: Path) -> None:
    game = GameInstallation(str(tmp_path))
    assert game.game_dir == tmp_path
    assert not game.vanilla.path.exists()
    directory = tmp_path / 'Content/Dialog'
    directory.mkdir(parents=True)
    english = directory / 'English.txt'
    english.write_bytes(b'TITLE=First')
    catalog = game.vanilla.dialog_catalog()
    assert catalog['en']['title'] == 'First'
    english.write_bytes(b'TITLE=Second')
    assert game.vanilla.dialog_catalog()['en']['title'] == 'Second'
    assert catalog['en']['title'] == 'First'


def test_lazy_catalog_opens_once_per_batch_and_keeps_no_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, archives: list[ZipFile]
) -> None:
    path = tmp_path / 'Example.zip'
    reads: list[str] = []
    read = fs.ZipPath.read_bytes

    def read_file(member: fs.ZipPath) -> bytes:
        reads.append(member.name)
        return read(member)

    monkeypatch.setattr(fs.ZipPath, 'read_bytes', read_file)
    mod = LocalMod(path)
    game = GameInstallation(tmp_path)
    base = game.vanilla.dialog_catalog()
    catalog = mod.dialog_catalog()
    merged = dialog.Catalog.merge([base, catalog])
    assert archives == []
    directory = tmp_path / 'Content/Dialog'
    directory.mkdir(parents=True)
    (directory / 'English.txt').write_text('NAME=Base\nTITLE={+NAME}', encoding='utf-8')
    with ZipFile(path, 'w') as output:
        output.writestr('Dialog/English.txt', 'NAME=Mod')
        output.writestr('Dialog/Simplified Chinese.txt', 'TITLE=中文')
        output.writestr('Dialog/French.txt', b'BAD=\xff')
    merged.preload(iter(['zh-cn', 'en', 'en', 'ja']))
    assert len(archives) == 1 and archives[0].fp is None
    assert reads == ['English.txt', 'Simplified Chinese.txt']
    assert set(merged) == {'en', 'zh-cn', 'fr'}
    assert Localizer(merged, 'zh-cn').get('title') == '中文'
    assert merged['en']['TITLE'] == 'Mod'
    assert base['en']['TITLE'] == 'Base'
    assert catalog['en']['NAME'] == 'Mod'
    merged.preload(['en'])
    assert len(archives) == 1
    with pytest.raises(dialog.DialogReadError) as raised:
        merged['fr']
    assert isinstance(raised.value.path, fs.CompositePath)
    assert raised.value.path.outer == path
    assert raised.value.path.inner.as_posix() == 'Dialog/French.txt'
    assert len(archives) == 2 and archives[1].fp is None
    assert merged['en']['TITLE'] == 'Mod'


def test_reader_distinguishes_absent_empty_and_zero_module_manifests(tmp_path: Path) -> None:
    path = tmp_path / 'everest.yaml'
    mod = LocalMod(tmp_path)
    with mod.open() as reader:
        assert reader.read_manifest() is None
        assert reader.read_collab_id() is None
        path.write_bytes(b'')
        assert reader.read_manifest() is None
        path.write_bytes(b'[]')
        assert reader.read_manifest() == ()
        path.write_bytes(b'\xff')
        with pytest.raises(UnicodeDecodeError) as caught:
            reader.read_manifest()
        assert caught.value.__notes__ == [f'While reading {path}.']


def test_local_mod_open_reports_errors_before_enter(tmp_path: Path) -> None:
    missing = LocalMod(tmp_path / 'Missing.zip')
    with pytest.raises(FileNotFoundError):
        missing.open()
    invalid = tmp_path / 'NotAMod.txt'
    invalid.touch()
    with pytest.raises(BadContentEntry):
        LocalMod(invalid).open()
    broken = tmp_path / 'Broken.zip'
    broken.write_bytes(b'not a zip')
    with pytest.raises(BadZipContentEntry):
        LocalMod(broken).open()


def test_reader_can_be_used_and_closed_without_entering_a_context(tmp_path: Path) -> None:
    path = tmp_path / 'Pack.zip'
    with ZipFile(path, 'w') as output:
        output.writestr('everest.yaml', '- Name: Example')
    reader = LocalMod(path).open()
    try:
        root = reader.root
        assert isinstance(root, fs.ZipPath)
        assert isinstance(root.fs.archive, ZipFile)
        assert root.fs.archive.fp is not None
        assert (manifest := reader.read_manifest()) and manifest[0].name == 'Example'
    finally:
        reader.close()
    assert root.fs.archive.fp is None
    reader.close()


def test_reader_and_scanner_each_open_one_archive_for_all_assets(
    tmp_path: Path, archives: list[ZipFile]
) -> None:
    path = tmp_path / 'Pack.zip'
    with ZipFile(path, 'w') as output:
        output.writestr('everest.yaml', '- Name: Example')
        output.writestr('CollabUtils2CollabID.txt', 'Pack')
        output.writestr('Maps/Pack/A.bin', b'bytes')
        output.writestr('Dialog/English.txt', 'REF={+NAME}\nNAME=First')
        output.writestr('Dialog/French.txt', b'BAD=\xff')
    mod = LocalMod(path)
    catalog = mod.dialog_catalog()
    opened_reader = mod.open()
    assert len(archives) == 1 and archives[0].fp is not None
    with opened_reader as reader:
        assert reader is opened_reader
        assert reader.read_manifest() is not None
        assert reader.read_collab_id() == 'Pack'
        (asset,) = reader.iter_maps()
        raw = reader.read_dialogs(languages={'en'})
        assert len(archives) == 1 and archives[0].fp is not None
    assert archives[0].fp is None
    assert raw['en']['REF'] == '{+NAME}'
    snapshot = ModScanner(dialog_languages={'en'}).read_mod_snapshot(path)
    assert snapshot is not None and snapshot.map_files == (asset.file_path,)
    assert snapshot.dialogs['en']['REF'] == '{+NAME}'
    assert len(archives) == 2 and archives[1].fp is None
    assert catalog['en']['REF'] == 'First'
    with ZipFile(path, 'w') as output:
        output.writestr('Dialog/English.txt', 'REF=Second')
    assert mod.dialog_catalog()['en']['REF'] == 'Second'
    assert catalog['en']['REF'] == 'First'


def test_zip_dialog_registration_order_matches_eager_scan(tmp_path: Path) -> None:
    path = tmp_path / 'Example.zip'
    with ZipFile(path, 'w') as output:
        output.writestr('everest.yaml', '- Name: Example')
        output.writestr('Dialog/english.txt', 'TITLE=First\nKEPT=yes')
        output.writestr('Dialog/English.txt', 'TITLE=Last')
        output.writestr('Dialog/Folder/English.txt', 'TITLE=Nested')
        output.writestr('Dialog/English.TXT', 'TITLE=Wrong extension')
        output.writestr('dialog/English.txt', 'TITLE=Wrong directory')
    mod = LocalMod(path)
    catalog = mod.dialog_catalog()
    assert list(catalog) == ['en']
    snapshot = ModScanner().read_mod_snapshot(path)
    assert snapshot is not None
    assert dict(snapshot.dialogs['en']) == dict(catalog['en']) == {'title': 'Last', 'kept': 'yes'}


@pytest.mark.parametrize('archive', [True, False])
def test_local_mod_reads_independent_assets_without_a_game_installation(
    tmp_path: Path, archive: bool
) -> None:
    source = tmp_path / ('Pack.zip' if archive else 'Pack')
    files = {
        'everest.yaml': '- Name: Local'.encode('utf-8-sig'),
        'CollabUtils2CollabID.txt': ' Pack\r\n'.encode('utf-8-sig'),
        'Maps/Pack/A.bin': b'bytes',
        'Dialog/English.txt': b'TITLE=\xff',
    }
    if archive:
        with ZipFile(source, 'w') as output:
            for name, data in files.items():
                output.writestr(name, data)
    else:
        for name, data in files.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    mod = LocalMod(str(source))
    with mod.open() as reader:
        assert reader.source is mod and reader.is_archive == archive
        assert (manifest := reader.read_manifest()) and manifest[0].name == 'Local'
        assert reader.read_collab_id() == 'Pack'
        (map_file,) = reader.iter_maps()
    assert map_file.mod is mod
    with map_file.open() as stream:
        assert stream.read() == b'bytes'
    catalog = mod.dialog_catalog()
    assert list(catalog) == ['en']
    with pytest.raises(dialog.DialogReadError):
        catalog['en']


def test_vanilla_reports_a_disappearing_language_file_and_can_read_a_replacement(
    tmp_path: Path,
) -> None:
    folder = tmp_path / 'Content/Dialog'
    folder.mkdir(parents=True)
    file = folder / 'English.txt'
    file.write_bytes(b'TITLE=First')
    catalog = GameInstallation(tmp_path).vanilla.dialog_catalog()
    assert 'en' in catalog
    file.unlink()
    with pytest.raises(dialog.DialogReadError) as raised:
        catalog['en']
    assert raised.value.path == file
    assert isinstance(raised.value.cause, FileNotFoundError)
    file.write_bytes(b'TITLE=New')
    assert catalog['en']['TITLE'] == 'New'
