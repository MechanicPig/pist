from pathlib import Path
from zipfile import ZipFile

import pytest

import berries.filesystem as fs
from berries import GameInstallation, Localizer, LocalMod
from berries.game import dialog
from berries.game.content import ContentZipFile
from berries.game.mod_scan import ModScanner


def test_local_sources_keep_path_identity_and_reuse_dialogs(tmp_path: Path) -> None:
    path = tmp_path / 'Example.zip'
    mod = LocalMod(str(path))
    assert mod.path == path
    assert mod.dialogs is mod.dialogs
    assert len({mod, LocalMod(path), LocalMod(tmp_path / 'Other.zip')}) == 2

    game = GameInstallation(tmp_path)
    assert game.vanilla.path == tmp_path / 'Content'
    assert game.vanilla is game.vanilla


def test_installation_owns_its_vanilla_dialog_cache(tmp_path: Path) -> None:
    game = GameInstallation(str(tmp_path))
    assert game.path == tmp_path
    assert not game.vanilla.path.exists()
    directory = tmp_path / 'Content/Dialog'
    directory.mkdir(parents=True)
    english = directory / 'English.txt'
    english.write_bytes(b'TITLE=First')
    assert game.vanilla.dialogs['en']['title'] == 'First'
    english.write_bytes(b'TITLE=Second')
    other = GameInstallation(tmp_path)
    assert other.vanilla.dialogs['en']['title'] == 'Second'
    assert game.vanilla.dialogs['en']['title'] == 'First'
    assert other != game
    assert other.vanilla != game.vanilla


def test_lazy_catalog_opens_once_per_batch_and_keeps_no_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / 'Example.zip'
    archives: list[ContentZipFile] = []
    opened = ContentZipFile.__init__
    reads: list[str] = []
    read = fs.ZipPath.read_bytes

    def track(archive: ContentZipFile, source: Path) -> None:
        opened(archive, source)
        archives.append(archive)

    def read_file(member: fs.ZipPath) -> bytes:
        reads.append(member.name)
        return read(member)

    monkeypatch.setattr(ContentZipFile, '__init__', track)
    monkeypatch.setattr(fs.ZipPath, 'read_bytes', read_file)
    mod = LocalMod(path)
    game = GameInstallation(tmp_path)
    base = game.vanilla.dialogs
    merged = dialog.Catalog.merge([base, mod.dialogs])
    assert archives == []
    directory = tmp_path / 'Content/Dialog'
    directory.mkdir(parents=True)
    (directory / 'English.txt').write_text('NAME=Base\nTITLE={+NAME}', encoding='utf-8')
    with ZipFile(path, 'w') as output:
        output.writestr('Dialog/English.txt', 'NAME=Mod')
        output.writestr('Dialog/Simplified Chinese.txt', 'TITLE=中文')
        output.writestr('Dialog/French.txt', b'BAD=\xff')
    merged.preload(['zh-cn', 'en', 'en', 'ja'])
    assert len(archives) == 1 and archives[0].fp is None
    assert reads == ['English.txt', 'Simplified Chinese.txt']
    assert set(merged) == {'en', 'zh-cn', 'fr'}
    assert Localizer(merged, 'zh-cn').get('title') == '中文'
    assert merged['en']['TITLE'] == 'Mod'
    assert base['en']['TITLE'] == 'Base'
    assert mod.dialogs['en']['NAME'] == 'Mod'
    merged.preload(['en'])
    assert len(archives) == 1
    with pytest.raises(dialog.DialogReadError) as raised:
        merged['fr']
    assert isinstance(raised.value.path, fs.CompositePath)
    assert raised.value.path.outer == path
    assert raised.value.path.inner.as_posix() == 'Dialog/French.txt'
    assert len(archives) == 2 and archives[1].fp is None
    assert merged['en']['TITLE'] == 'Mod'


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
    assert list(mod.dialogs) == ['en']
    scanned = ModScanner(tmp_path).read_mod(path)
    assert scanned is not None
    assert (
        dict(scanned.dialogs['en']) == dict(mod.dialogs['en']) == {'title': 'Last', 'kept': 'yes'}
    )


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
    assert (manifest := mod.read_manifest()) and manifest[0].name == 'Local'
    assert mod.read_collab_id() == 'Pack'
    (map_file,) = mod.iter_maps()
    assert map_file.mod is mod
    with map_file.open() as stream:
        assert stream.read() == b'bytes'
    assert list(mod.dialogs) == ['en']
    with pytest.raises(dialog.DialogReadError):
        mod.dialogs['en']


def test_vanilla_reports_a_disappearing_language_file_and_can_read_a_replacement(
    tmp_path: Path,
) -> None:
    folder = tmp_path / 'Content/Dialog'
    folder.mkdir(parents=True)
    file = folder / 'English.txt'
    file.write_bytes(b'TITLE=First')
    vanilla = GameInstallation(tmp_path).vanilla
    assert 'en' in vanilla.dialogs
    file.unlink()
    with pytest.raises(dialog.DialogReadError) as raised:
        vanilla.dialogs['en']
    assert raised.value.path == file
    assert isinstance(raised.value.cause, FileNotFoundError)
    file.write_bytes(b'TITLE=New')
    assert vanilla.dialogs['en']['TITLE'] == 'New'
