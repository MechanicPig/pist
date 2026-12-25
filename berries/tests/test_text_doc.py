"""Format-independent one-shot text document adapters."""

from codecs import getreader
from io import BytesIO, StringIO, TextIOWrapper
from typing import IO, cast
lazy from pathlib import Path
lazy from typing import Self

import pytest

from berries.file_io import read_text
from berries.text_doc_io import TextDocIOMixin


class Note(TextDocIOMixin):
    def __init__(self) -> None:
        self.text = ''

    @classmethod
    def fromstring(cls, data: str, /) -> Self:
        result = cls()
        result.text = data
        return result

    def tostring(self) -> str:
        return self.text


class PrefixedNote(Note):
    @classmethod
    def fromstring(cls, data: str, /, *, prefix: str = '') -> Self:
        result = cls()
        result.text = prefix + data
        return result


def test_read_forwards_parser_arguments_without_retaining_them(tmp_path: Path) -> None:
    path = tmp_path / 'note'
    path.write_text('你好', encoding='utf-8')
    for note in (
        PrefixedNote.read(path, prefix='note: '),
        PrefixedNote.read(StringIO('你好'), prefix='note: '),
        PrefixedNote.fromstring('你好', prefix='note: '),
    ):
        assert isinstance(note, PrefixedNote)
        assert note.tostring() == 'note: 你好'
        assert not hasattr(note, 'prefix')


def test_invalid_parser_arguments_fail_without_closing_input() -> None:
    stream = StringIO('unread')
    with pytest.raises(TypeError):
        Note.read(stream, unknown=True)  # pyright: ignore[reportCallIssue]
    assert not stream.closed
    with pytest.raises(TypeError):
        Note.fromstring('contents', unknown=True)  # pyright: ignore[reportCallIssue]


def test_fromstring_treats_strings_as_contents_not_paths(tmp_path: Path) -> None:
    path = tmp_path / 'note'
    path.write_text('你好', encoding='utf-8')
    assert Note.read(path).tostring() == '你好'
    assert Note.read(str(path)).tostring() == '你好'
    assert Note.fromstring(str(path)).tostring() == str(path)


def test_text_streams_use_current_cursor_without_taking_ownership() -> None:
    text = StringIO('prefix:你好')
    text.seek(7)
    note = Note.read(text)
    assert note.tostring() == '你好' and not text.closed

    text_output = StringIO('prefix:long-tail')
    text_output.seek(7)
    note.write(text_output)
    assert text_output.getvalue() == 'prefix:你好ng-tail' and not text_output.closed


def test_text_stream_owns_its_encoding_while_paths_use_utf8(tmp_path: Path) -> None:
    note = Note.fromstring('你好')
    binary = BytesIO()
    text = TextIOWrapper(binary, encoding='utf-16', newline='')
    try:
        note.write(text)
        text.flush()
        assert binary.getvalue().decode('utf-16') == '你好'
        text.seek(0)
        assert Note.read(text).tostring() == '你好'
    finally:
        text.detach()
    path = tmp_path / 'note'
    note.write(path)
    assert path.read_bytes() == '你好'.encode()
    assert read_text(path) == '你好'


def test_read_text_uses_the_stream_result() -> None:
    text = '你好'
    with BytesIO(text.encode('utf-8')) as source:
        reader = cast(IO[str], getreader('utf-8')(source))
        assert read_text(reader) == text
        assert not source.closed
    with BytesIO(text.encode('gbk')) as source:
        assert read_text(source, encoding='gbk') == text
        assert not source.closed


def test_text_write_accepts_short_write_without_retrying() -> None:
    class ShortText(StringIO):
        def write(self, text: str, /) -> int:
            return super().write(text[:1])

    output = ShortText()
    Note.fromstring('你好').write(output)
    assert output.getvalue() == '你' and not output.closed


@pytest.mark.parametrize(
    ('newline', 'contents', 'expected'),
    [('', 'one\r\ntwo\n', b'one\r\ntwo\n'), ('\r\n', 'one\ntwo\n', b'one\r\ntwo\r\n')],
)
def test_text_path_newline(tmp_path: Path, newline: str, contents: str, expected: bytes) -> None:
    path = tmp_path / 'note'
    assert Note.fromstring(contents).write(path, 'utf-8', newline) == len(contents)
    assert path.read_bytes() == expected
    assert read_text(path, encoding='utf-8', newline='') == expected.decode('utf-8')
    assert read_text(path, encoding='utf-8') == 'one\ntwo\n'


def test_read_adds_file_context_without_wrapping_the_decoder_error(tmp_path: Path) -> None:
    error = ValueError('invalid contents')

    class InvalidNote(Note):
        @classmethod
        def fromstring(cls, data: str, /) -> Self:
            raise error

    path = tmp_path / 'note'
    path.write_text('invalid', encoding='utf-8')
    with pytest.raises(ValueError) as caught:
        InvalidNote.read(path)
    assert caught.value is error
    assert error.__notes__ == [f'While reading {path}.']


def test_fromstring_does_not_invent_a_file_source() -> None:
    error = ValueError('invalid contents')

    class InvalidNote(Note):
        @classmethod
        def fromstring(cls, data: str, /) -> Self:
            raise error

    with pytest.raises(ValueError) as caught:
        InvalidNote.fromstring('invalid')
    assert caught.value is error
    assert not getattr(error, '__notes__', ())
