"""File access for document models backed by XML."""

import os
from typing import IO, Protocol, cast, overload

lazy from lxml import etree

from berries.file_io import read_binary, write_text
from berries.game.saves.codecs.xml import tree
from berries.game.saves.codecs.xml.model import XmlModel
from berries.text_doc_io import SupportsFromBytes, SupportsFromString
lazy from berries.types import AnyFile, StrPath

_MISSING = sentinel('_MISSING')


class _XmlReader[**P, T](SupportsFromString[P, T], SupportsFromBytes[P, T], Protocol): ...


class XmlFile(XmlModel):
    """An XML model with one-shot file access."""

    @classmethod
    def read[**P, T](
        cls: type[_XmlReader[P, T]], file: AnyFile, /, *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """Read decoded XML text or let the parser detect the encoding of bytes."""
        if 'encoding' in kwargs:
            raise TypeError('read() detects the XML encoding from the file.')
        data = read_binary(file) if isinstance(file, (str, os.PathLike)) else file.read()
        try:
            if isinstance(data, str):
                return cls.fromstring(data, *args, **kwargs)
            return cls.frombytes(data, *args, **kwargs)
        except ValueError as error:
            error.add_note(f'While reading {file!s}.')
            raise

    @staticmethod
    def _parse_root(data: str | bytes, name: str, *, encoding: str | None = None) -> etree.Element:
        root = tree.parse(data, encoding=encoding).getroot()
        if root.tag != name:
            raise ValueError(f'Expected {name} XML root.')
        return root

    @overload
    def write(
        self, file: StrPath, encoding: str | None = None, newline: str | None = None
    ) -> int: ...

    @overload
    def write(self, file: IO[bytes], encoding: str | None = None) -> int: ...

    @overload
    def write(self, file: IO[str]) -> int: ...

    def write(self, file: AnyFile, *args, **kwargs) -> int:
        """Write XML and return the count from the destination's write()."""
        if isinstance(file, (str, os.PathLike)):
            return self._write_to_path(file, *args, **kwargs)
        stream_encoding = cast(str | _MISSING | None, getattr(file, 'encoding', _MISSING))
        if stream_encoding is not _MISSING:
            return self._write_to_text_io((cast(IO[str], file), stream_encoding), *args, **kwargs)
        return self._write_to_binary_io(cast(IO[bytes], file), *args, **kwargs)

    def _write_to_path(
        self, file: StrPath, encoding: str | None = None, newline: str | None = None
    ) -> int:
        if encoding is None:
            return write_text(file, self.tostring(), 'utf-8', newline)
        data = self.tobytes(encoding)
        if newline is not None:
            return write_text(file, data.decode(encoding), encoding, newline)
        with open(file, 'wb') as fp:
            return fp.write(data)

    def _write_to_text_io(self, file: tuple[IO[str], str | None]) -> int:
        fp, encoding = file
        if isinstance(encoding, str):
            return fp.write(self.tobytes(encoding).decode(encoding))
        return fp.write(self.tostring())

    def _write_to_binary_io(self, file: IO[bytes], encoding: str | None = None) -> int:
        data = self.tostring().encode('utf-8') if encoding is None else self.tobytes(encoding)
        return file.write(data)
