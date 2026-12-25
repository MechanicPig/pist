"""One-shot file I/O, independent document lifetimes and borrowed streams."""

from copy import copy, deepcopy
from io import BytesIO, StringIO, TextIOWrapper
lazy from pathlib import Path
lazy from typing import Self

import pytest

from berries.text_doc_io import TextDocIOMixin


class TextDoc(TextDocIOMixin):
    def __init__(self) -> None:
        self.text = ''

    @classmethod
    def fromstring(cls, data: str, /) -> Self:
        result = cls()
        result.text = data
        return result

    def tostring(self) -> str:
        if self.text == 'invalid':
            raise ValueError('Cannot encode invalid data.')
        return self.text


def test_read_releases_source_and_edits_require_explicit_write(tmp_path: Path) -> None:
    source = tmp_path / 'source'
    target = tmp_path / 'target'
    source.write_bytes(b'original')
    doc = TextDoc.read(source)
    source.unlink()
    assert doc.text == 'original'
    doc.text = 'edited'
    assert not source.exists() and not target.exists()
    doc.write(target)
    assert target.read_bytes() == b'edited'
    doc.text = 'again'
    doc.write(target)
    doc.write(source)
    assert target.read_bytes() == source.read_bytes() == b'again'


def test_empty_document_can_write_without_reading(tmp_path: Path) -> None:
    doc = TextDoc()
    assert doc.text == ''
    doc.text = 'new'
    path = tmp_path / 'new'
    doc.write(str(path))
    assert TextDoc.read(str(path)).text == 'new'


def test_text_file_reads_utf8_bytes_and_writes_utf8_paths(tmp_path: Path) -> None:
    text = '你好\r\n'
    data = text.encode('utf-8')
    path = tmp_path / 'save'
    path.write_bytes(data)
    assert TextDoc.frombytes(data).text == text
    assert TextDoc.read(path).text == text
    with BytesIO(b'prefix' + data) as stream:
        stream.seek(len(b'prefix'))
        doc = TextDoc.read(stream)
        assert doc.text == text and not stream.closed
    assert doc.write(path, newline='') == len(text)
    assert path.read_bytes() == data


@pytest.mark.parametrize('encoding', [None, 'gbk', 'utf-16'])
def test_text_file_writes_binary_streams(encoding: str | None) -> None:
    doc = TextDoc.fromstring('你好')
    data = doc.text.encode('utf-8' if encoding is None else encoding)
    with BytesIO(b'prefix:') as stream:
        stream.seek(len(b'prefix:'))
        assert doc.write(stream, encoding=encoding) == len(data)
        assert stream.getvalue() == b'prefix:' + data and not stream.closed


def test_encoding_failure_does_not_open_or_truncate_target(tmp_path: Path) -> None:
    path = tmp_path / 'source'
    path.write_bytes(b'original')
    doc = TextDoc.read(path)
    doc.text = 'invalid'
    with pytest.raises(ValueError, match='encode'):
        doc.write(path)
    assert path.read_bytes() == b'original'
    doc.text = 'fixed'
    doc.write(path)
    assert path.read_bytes() == b'fixed'


def test_borrowed_streams_follow_current_cursor_without_truncating_or_closing() -> None:
    source = StringIO('prefix:original')
    source.seek(7)
    doc = TextDoc.read(source)
    source.close()
    assert doc.text == 'original'
    doc.text = 'new'
    target = StringIO('prefix:old-long-tail')
    target.seek(7)
    doc.write(target)
    assert target.getvalue() == 'prefix:new-long-tail'
    assert not target.closed


def test_borrowed_stream_is_not_closed_on_decode_or_encode_failure() -> None:
    with TextIOWrapper(BytesIO(b'\xff'), encoding='utf-8') as source:
        with pytest.raises(UnicodeDecodeError):
            TextDoc.read(source)
        assert not source.closed
    doc = TextDoc()
    doc.text = 'invalid'
    target = StringIO('original')
    with pytest.raises(ValueError):
        doc.write(target)
    assert target.getvalue() == 'original' and target.tell() == 0 and not target.closed


def test_nonseekable_streams_are_supported() -> None:
    class ForwardOnly(StringIO):
        def seek(self, offset: int, whence: int = 0) -> int:
            raise OSError('No seeking')

        def seekable(self) -> bool:
            return False

    source = ForwardOnly('original')
    doc = TextDoc.read(source)
    target = ForwardOnly()
    doc.write(target)
    assert target.getvalue() == 'original'
    assert not source.closed and not target.closed


def test_save_write_accepts_short_write_without_retrying() -> None:
    class ShortStream(StringIO):
        def write(self, data: str, /) -> int:
            return super().write(data[:1])

    doc = TextDoc()
    doc.text = 'new'
    target = ShortStream()
    assert doc.write(target) == 1
    assert target.getvalue() == 'n' and not target.closed
    complete = StringIO()
    doc.write(complete)
    assert complete.getvalue() == 'new'


def test_write_errors_leave_memory_usable(tmp_path: Path) -> None:
    doc = TextDoc()
    doc.text = 'new'
    with pytest.raises(FileNotFoundError):
        doc.write(tmp_path / 'missing' / 'save')
    assert doc.text == 'new'
    doc.write(tmp_path / 'save')
    assert (tmp_path / 'save').read_bytes() == b'new'


def test_saves_support_standard_copy_without_file_sessions() -> None:
    doc = TextDoc.fromstring('original')
    for copier in (copy, deepcopy):
        cloned = copier(doc)
        assert cloned is not doc
        assert cloned.text == doc.text
    for name in ('close', 'closed', '__enter__', '__exit__', 'copy'):
        assert not hasattr(doc, name)
