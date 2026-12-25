"""Static contracts for text and binary file inputs."""

# pyright: reportUnnecessaryTypeIgnoreComment=error

from typing import assert_type
from zipfile import ZipInfo
lazy from collections.abc import Mapping
lazy from io import BytesIO, StringIO
lazy from pathlib import Path
lazy from typing import Self
lazy from zipfile import ZipFile

from collex.proxy import MappingProxy

import berries.filesystem as fs
from berries.file_io import read_binary, read_text, write_binary, write_text
from berries.game.saves.files.main import MainSave
from berries.text_doc_io import TextDocIOMixin
lazy from berries.types import AnyFile, BinaryFile, StrPath, TextFile


def check_zip_members(archive: ZipFile, aliases: Mapping[str, ZipInfo]) -> None:
    view = fs.ZipFileSystem(archive, members=aliases)
    assert_type(view.members, MappingProxy[str, ZipInfo])


def check_shared_file_types(
    path: StrPath, text: TextFile, binary: BinaryFile, source: AnyFile
) -> None:
    assert_type(read_binary(path), bytes)
    assert_type(read_binary(binary), bytes)
    assert_type(read_text(text), str)
    assert_type(read_text(source), str)
    read_binary(text)  # pyright: ignore[reportArgumentType]
    read_binary(b'file.bin')  # pyright: ignore[reportArgumentType]


class ReadOnlyDoc(TextDocIOMixin):
    @classmethod
    def fromstring(cls, data: str, /) -> Self:
        return cls()


class WriteOnlyDoc(TextDocIOMixin):
    def tostring(self) -> str:
        return ''


def check_read_and_write_capabilities(text: StringIO, binary: BytesIO) -> None:
    assert_type(ReadOnlyDoc.read(text), ReadOnlyDoc)
    assert_type(WriteOnlyDoc().write(text), int)
    assert_type(WriteOnlyDoc().write(binary, encoding='gbk'), int)
    WriteOnlyDoc().write(text, encoding='gbk')  # pyright: ignore[reportCallIssue, reportArgumentType]
    ReadOnlyDoc().write(text)  # pyright: ignore[reportAttributeAccessIssue]
    WriteOnlyDoc.read(text)  # pyright: ignore[reportAttributeAccessIssue]


def check_file_inputs(path: Path, text: StringIO, binary: BytesIO, save: MainSave) -> None:
    assert_type(read_text(path), str)
    assert_type(read_text(text), str)
    assert_type(write_text(text, ''), int)
    assert_type(read_binary(path), bytes)
    assert_type(read_binary(binary), bytes)
    write_binary(binary, b'')
    assert_type(MainSave.read(binary), MainSave)
    assert_type(save.tostring(), str)
    assert_type(save.write(text), int)

    assert_type(read_text(binary, encoding='gbk'), str)
    assert_type(write_text(binary, '', encoding='gbk'), int)
    assert_type(MainSave.read(text, strict=False), MainSave)
    MainSave.read(path, encoding='UTF-16')  # pyright: ignore[reportCallIssue]
    assert_type(save.write(binary, encoding='GBK'), int)
    save.write(text, encoding='GBK')  # pyright: ignore[reportCallIssue, reportArgumentType]
