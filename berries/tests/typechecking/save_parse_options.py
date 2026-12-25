"""Static contracts for save parser arguments and return types."""

# pyright: reportUnnecessaryTypeIgnoreComment=error

from typing import assert_type
lazy from io import BytesIO, StringIO
lazy from typing import ClassVar, Self

from berries.game.saves.files.enders_blender import EndersBlenderSave
from berries.game.saves.files.main import MainSave
from berries.game.saves.files.mod_backup import ModBackupSave
from berries.game.saves.files.save import ModSave
from berries.text_doc_io import TextDocIOMixin
lazy from berries.game.saves.slot import SaveSlot


class ExampleSave(TextDocIOMixin, ModSave):
    module_name: ClassVar[str] = 'Example'

    def __init__(self, text: str) -> None:
        self.text = text

    @classmethod
    def fromstring(cls, data: str, /, prefix: str, *, uppercase: bool) -> Self:
        return cls(prefix + (data.upper() if uppercase else data))

    def tostring(self) -> str:
        return self.text


def check_read_parser_signature(source: StringIO, xml: BytesIO) -> None:
    assert_type(MainSave.read(xml, strict=False), MainSave)
    assert_type(ModBackupSave.read(xml), ModBackupSave)
    assert_type(EndersBlenderSave.read(source, strict=False), EndersBlenderSave)
    assert_type(EndersBlenderSave.read(xml, encoding='gbk', strict=False), EndersBlenderSave)
    EndersBlenderSave.read(source, encoding='gbk')  # pyright: ignore[reportArgumentType]
    MainSave.read(xml, strcit=False)  # pyright: ignore[reportCallIssue]


def check_xml_byte_entries(source: bytes, save: MainSave) -> None:
    assert_type(MainSave.frombytes(source, encoding='GB18030'), MainSave)
    assert_type(ModBackupSave.frombytes(source, strict=False), ModBackupSave)
    assert_type(save.tobytes('UTF-8'), bytes)
    MainSave.fromstring(source)  # pyright: ignore[reportArgumentType]
    MainSave.frombytes('text')  # pyright: ignore[reportArgumentType]
    save.tobytes()  # pyright: ignore[reportCallIssue]


def check_mod_parser_signature(slot: SaveSlot, source: StringIO, binary: BytesIO) -> None:
    assert_type(slot.mod(ExampleSave, 'room: ', uppercase=True), ExampleSave)
    assert_type(ExampleSave.read(source, 'room: ', uppercase=True), ExampleSave)
    assert_type(ExampleSave.read(binary, 'room: ', uppercase=True), ExampleSave)
    assert_type(ExampleSave.frombytes(b'abc', 'room: ', uppercase=True), ExampleSave)
    assert_type(slot.mod(EndersBlenderSave, strict=False), EndersBlenderSave)
    assert_type(slot.mod(EndersBlenderSave, encoding='gbk', strict=False), EndersBlenderSave)

    slot.mod(ExampleSave, uppercase=True)  # pyright: ignore[reportCallIssue]
    ExampleSave.read(binary, uppercase=True)  # pyright: ignore[reportCallIssue]
    slot.mod(ExampleSave, 'room: ')  # pyright: ignore[reportCallIssue]
    slot.mod(ExampleSave, 'room: ', uppercase='yes')  # pyright: ignore[reportArgumentType]
    slot.mod(ExampleSave, 'room: ', uppercase=True, upper_case=True)  # pyright: ignore[reportCallIssue]
    slot.mod(EndersBlenderSave, strcit=False)  # pyright: ignore[reportCallIssue]
