"""Public save text APIs, default identities and stream encoding boundaries."""

from codecs import BOM_UTF8, BOM_UTF16_LE
from io import BytesIO, StringIO, TextIOWrapper
lazy from pathlib import Path
lazy from typing import Never

import pytest

from berries.file_io import BOM_CHAR
from berries.game.levels import LevelSide
from berries.game.saves.errors import BadProgressSave
from berries.game.saves.files.collab_utils2 import CollabUtils2Save
from berries.game.saves.files.enders_blender import EndersBlenderSave
from berries.game.saves.files.main import MainSave
from berries.game.saves.files.mod_backup import ModBackupSave
from berries.game.saves.paths import mod_save_path
from berries.game.saves.slot import SaveSlot
from test_support.save_docs import normal_save_xml, require_map
lazy from berries.game.saves.conflicts import CampaignConflictContext

_MODES = '<Modes>' + '<AreaModeStats TimePlayed="170000" Deaths="2"/>' * 3 + '</Modes>'
_VANILLA = normal_save_xml(
    f'<SaveData><Name>你好</Name><Areas><AreaStats ID="1">{_MODES}</AreaStats></Areas>'
    '<CurrentSession InArea="true" Level="room" Time="0" Deaths="0" DeathsInCurrentLevel="0">'
    '<Area ID="1" Mode="BSide"/><OldStats ID="1"><Modes><AreaModeStats/><AreaModeStats/><AreaModeStats/></Modes></OldStats></CurrentSession></SaveData>'
)


@pytest.mark.parametrize(
    ('save_type', 'source'),
    (
        (
            MainSave,
            normal_save_xml('<SaveData><Name>你好</Name><TotalDeaths>2</TotalDeaths></SaveData>'),
        ),
        (
            ModBackupSave,
            '<ModSaveData><LevelSets><LevelSetStats Name="你好"/></LevelSets></ModSaveData>',
        ),
        (CollabUtils2Save, 'SpeedBerryPBs: {Map: 170000}\nLearnedTech: {Collab: [你好]}\n'),
        (EndersBlenderSave, 'mapDict_roomStat_firstClear_roomOrder: {Map: []}\n'),
    ),
)
def test_all_formats_support_string_bytes_and_text_streams(
    tmp_path: Path,
    save_type: type[MainSave | ModBackupSave | CollabUtils2Save | EndersBlenderSave],
    source: str,
) -> None:
    save = save_type.fromstring(source)
    before = save.tostring()
    assert isinstance(before, str)
    raw = source.encode('utf-8')
    assert save_type.frombytes(raw).tostring() == before
    assert save_type.read(BytesIO(raw)).tostring() == before
    with StringIO('prefix' + source) as stream:
        stream.seek(len('prefix'))
        assert save_type.read(stream).tostring() == before
        assert not stream.closed

    text_output = StringIO()
    save.write(text_output)
    assert text_output.getvalue() == before and not text_output.closed
    path = tmp_path / 'save'
    save.write(path)
    assert save_type.read(path).tostring() == before


@pytest.mark.parametrize('encoding', ['utf-8', 'utf-8-sig', 'utf-16', 'gbk'])
def test_yaml_reads_encoded_paths_and_streams(tmp_path: Path, encoding: str) -> None:
    raw = 'LearnedTech: {Collab: [你好]}\n'.encode(encoding)
    expected = {'Collab': {'你好'}}
    path = tmp_path / 'save.celeste'
    path.write_bytes(raw)
    explicit = encoding if encoding == 'gbk' else None
    assert CollabUtils2Save.frombytes(raw, encoding=explicit).learned_tech == expected
    assert CollabUtils2Save.read(path, encoding=explicit).learned_tech == expected
    with BytesIO(b'prefix' + raw) as stream:
        stream.seek(len(b'prefix'))
        assert CollabUtils2Save.read(stream, encoding=explicit).learned_tech == expected
        assert not stream.closed


@pytest.mark.parametrize('encoding', [None, 'utf-16', 'gbk'])
def test_yaml_writes_encoded_paths_and_binary_streams(tmp_path: Path, encoding: str | None) -> None:
    save = CollabUtils2Save.fromstring('LearnedTech: {Collab: [你好]}\n')
    text = save.tostring()
    codec = 'utf-8' if encoding is None else encoding
    path = tmp_path / 'save.celeste'
    assert save.write(path, encoding=encoding, newline='\r\n') == len(text)
    assert path.read_bytes() == text.replace('\n', '\r\n').encode(codec)
    assert CollabUtils2Save.read(path, encoding=encoding).learned_tech == save.learned_tech
    with BytesIO() as stream:
        expected = text.encode(codec)
        assert save.write(stream, encoding=encoding) == len(expected)
        assert stream.getvalue() == expected
        assert not stream.closed


def test_yaml_slot_read_forwards_encoding_and_strict(tmp_path: Path) -> None:
    path = mod_save_path(tmp_path, 0, module_name=EndersBlenderSave.module_name)
    path.write_bytes('mapDict_roomStat_firstClear_timer: {Pack/地图: {room: 1}}\n'.encode('gbk'))
    slot = SaveSlot(tmp_path, 0)
    with pytest.raises(BadProgressSave):
        slot.mod(EndersBlenderSave, encoding='gbk')
    save = slot.mod(EndersBlenderSave, encoding='gbk', strict=False)
    assert 'Pack/地图' in save.first_clear


def test_default_vanilla_mapping_applies_to_every_main_entry_point(tmp_path: Path) -> None:
    path = tmp_path / '0.celeste'
    path.write_text(_VANILLA, encoding='utf-8')
    for save in (
        MainSave.fromstring(_VANILLA),
        MainSave.frombytes(_VANILLA.encode('utf-8')),
        MainSave.read(path),
        MainSave.read(BytesIO(_VANILLA.encode())),
        SaveSlot(tmp_path, 0).main(),
    ):
        sid = 'Celeste/1-ForsakenCity'
        assert require_map(save.vanilla.levels[sid].maps[LevelSide.A]).deaths == 2
        assert save.current_map == (sid, LevelSide.B)
        assert f'SID="{sid}"' not in save.tostring()


@pytest.mark.parametrize(
    ('encoding', 'declaration', 'bom'),
    [
        ('GB18030', 'GB18030', b''),
        ('UTF-16', 'UTF-16', BOM_UTF16_LE),
        ('utf-8-sig', 'UTF-8', BOM_UTF8),
    ],
)
def test_xml_bytes_carry_the_matching_encoding(
    tmp_path: Path, encoding: str, declaration: str, bom: bytes
) -> None:
    for save in (
        MainSave(name='中文 café'),
        ModBackupSave.fromstring(
            '<ModSaveData><LevelSets><LevelSetStats Name="中文 café"/></LevelSets></ModSaveData>'
        ),
    ):
        data = save.tobytes(encoding)
        assert data.startswith(bom)
        assert (
            data.decode(encoding)
            .lstrip(BOM_CHAR)
            .startswith(f"<?xml version='1.0' encoding='{declaration}'?>")
        )
        assert type(save).frombytes(data).tostring() == save.tostring()
        path = tmp_path / 'save.celeste'
        path.write_bytes(data)
        assert type(save).read(path).tostring() == save.tostring()
        with BytesIO(b'test' + data) as stream:
            stream.seek(4)
            assert type(save).read(stream).tostring() == save.tostring()
            assert not stream.closed


def test_explicit_encoding_reads_xml_bytes_without_a_declaration() -> None:
    data = _VANILLA.encode('gb18030')
    with pytest.raises(ValueError, match='Invalid XML'):
        MainSave.frombytes(data)
    assert MainSave.frombytes(data, encoding='GB18030').name == '你好'


@pytest.mark.parametrize('encoding', [None, 'GBK'])
def test_xml_write_to_path_and_binary_stream(tmp_path: Path, encoding: str | None) -> None:
    save = MainSave(name='中文')
    expected = save.tostring().encode('utf-8') if encoding is None else save.tobytes(encoding)
    path = tmp_path / 'save.celeste'
    assert save.write(path, encoding=encoding) == (
        len(save.tostring()) if encoding is None else len(expected)
    )
    assert path.read_bytes() == expected
    with BytesIO() as stream:
        assert save.write(stream, encoding=encoding) == len(expected)
        assert stream.getvalue() == expected
        assert not stream.closed


@pytest.mark.parametrize(
    ('encoding', 'declared'),
    [('cp936', 'GBK'), ('utf_8', 'UTF-8'), ('utf-16-le', 'UTF-16LE'), ('latin_1', 'ISO-8859-1')],
)
def test_xml_write_uses_the_text_stream_encoding(encoding: str, declared: str) -> None:
    save = MainSave(name='中文 café')
    with BytesIO() as target:
        stream = TextIOWrapper(target, encoding=encoding, newline='\r\n')
        try:
            count = save.write(stream)
            stream.flush()
            data = target.getvalue()
            text = data.decode(encoding)
            assert text.startswith(f"<?xml version='1.0' encoding='{declared}'?>\r\n")
            assert count == len(text.replace('\r\n', '\n'))
            assert MainSave.frombytes(data).name == save.name
        finally:
            stream.detach()


def test_xml_write_rejects_unsupported_stream_options_before_writing() -> None:
    save = MainSave()
    with StringIO() as text:
        with pytest.raises(TypeError):
            save.write(text, 'GBK')  # pyright: ignore[reportCallIssue, reportArgumentType]
        with pytest.raises(TypeError):
            save.write(text, encoding=None)  # pyright: ignore[reportCallIssue, reportArgumentType]
        assert text.getvalue() == ''
    with BytesIO() as binary:
        with pytest.raises(TypeError):
            save.write(binary, newline=None)  # pyright: ignore[reportCallIssue, reportArgumentType]
        assert binary.getvalue() == b''


def test_xml_path_write_preserves_explicit_newline(tmp_path: Path) -> None:
    save = MainSave(name='中文')
    path = tmp_path / 'save.celeste'
    count = save.write(path, encoding='cp936', newline='\r\n')
    data = path.read_bytes()
    assert data.startswith(b"<?xml version='1.0' encoding='GBK'?>\r\n")
    assert count == len(data.decode('gbk').replace('\r\n', '\n'))
    assert MainSave.read(path).name == save.name


def test_utf16_input_and_text_output_do_not_carry_a_wrong_encoding_declaration() -> None:
    source = '<?xml version="1.0" encoding="utf-16"?>' + _VANILLA
    save = MainSave.frombytes(source.encode('utf-16'))
    assert save.name == '你好'
    assert MainSave.fromstring(source).name == '你好'
    assert not save.tostring().startswith('<?xml')
    binary = BytesIO()
    text = TextIOWrapper(binary, encoding='utf-16')
    try:
        save.write(text)
        text.flush()
        assert MainSave.frombytes(binary.getvalue()).name == '你好'
        text.seek(0)
        assert MainSave.read(text).name == '你好'
        assert not text.closed
    finally:
        text.detach()


def test_user_can_compare_before_after_without_handling_xml() -> None:
    save = MainSave.fromstring(normal_save_xml('<SaveData><TotalDeaths>2</TotalDeaths></SaveData>'))
    before = save.tostring()
    save.deaths += 1
    after = save.tostring()
    assert save.tostring() == after
    assert before != after
    assert MainSave.fromstring(before).deaths == 2
    assert MainSave.fromstring(after).deaths == 3


def test_string_entry_points_preserve_read_options_and_diagnostics() -> None:
    malformed = (
        f'<SaveData><Areas><AreaStats SID="Other/Map">{_MODES}</AreaStats></Areas></SaveData>'
    )
    malformed = normal_save_xml(malformed, complete=False)
    with pytest.raises(ValueError, match='Other/Map'):
        MainSave.fromstring(malformed)
    assert (
        MainSave.fromstring(malformed, strict=False).vanilla.levels['Other/Map'].sid == 'Other/Map'
    )
    with pytest.raises(ValueError, match='Invalid XML') as raw_error:
        MainSave.fromstring('<broken')
    assert not getattr(raw_error.value, '__notes__', ())
    stream = BytesIO(b'<broken')
    with pytest.raises(ValueError, match='Invalid XML') as file_error:
        MainSave.read(stream)
    assert file_error.value.__notes__ == [f'While reading {stream!r}.']


@pytest.mark.parametrize('save_type', (MainSave, ModBackupSave))
def test_fromstring_forwards_duplicate_policy_without_wrapping_callback_errors(
    save_type: type[MainSave | ModBackupSave],
) -> None:
    root = 'SaveData' if save_type is MainSave else 'ModSaveData'
    source = (
        f'<{root}><LevelSets>'
        '<LevelSetStats Name="Pack"/><LevelSetStats Name="Pack"/>'
        f'</LevelSets></{root}>'
    )
    error = ValueError('caller stopped')

    def stop(
        old: CampaignConflictContext,
        new: CampaignConflictContext,
    ) -> Never:
        raise error

    with pytest.raises(ValueError) as caught:
        save_type.fromstring(source, strict=False, on_campaign_conflict=stop)
    assert caught.value is error

    # Strict mode rejects duplicates without invoking the supplied callback.
    if save_type is MainSave:
        source = normal_save_xml(source)
    with pytest.raises(ValueError, match='Duplicate') as strict_error:
        save_type.fromstring(source, on_campaign_conflict=stop)
    assert strict_error.value is not error
