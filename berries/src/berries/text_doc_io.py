"""One-shot path and stream adapters for editable text documents."""

import os
from typing import Protocol, cast, overload
lazy from typing import IO

from .file_io import read_binary, write_text
lazy from .types import AnyFile, BinaryFile, StrPath


class SupportsFromString[**P, T](Protocol):
    """A class whose parser accepts text and format-specific arguments."""

    @classmethod
    def fromstring(cls, data: str, /, *args: P.args, **kwargs: P.kwargs) -> T: ...


class SupportsFromBytes[**P, T](Protocol):
    """A class whose parser accepts bytes and format-specific arguments."""

    @classmethod
    def frombytes(cls, data: bytes, /, *args: P.args, **kwargs: P.kwargs) -> T: ...


class SupportsToString(Protocol):
    """An object that can serialize itself as text."""

    def tostring(self) -> str: ...


class TextDocIOMixin:
    """Adapt text formats to paths and borrowed text or binary streams.

    Borrowed streams remain open, at their resulting cursor, without automatic
    seeking, truncation or flushing. No file state is retained.
    """

    @classmethod
    @overload
    def read[**P, T](
        cls: type[SupportsFromBytes[P, T]], file: BinaryFile, /, *args: P.args, **kwargs: P.kwargs
    ) -> T: ...

    @classmethod
    @overload
    def read[**P, T](
        cls: type[SupportsFromString[P, T]], file: IO[str], /, *args: P.args, **kwargs: P.kwargs
    ) -> T: ...

    @classmethod
    def read(cls: type, file: AnyFile, /, *args, **kwargs) -> object:
        """Read once and forward parser parameters to the appropriate entry point."""
        data = read_binary(file) if isinstance(file, (str, os.PathLike)) else file.read()
        try:
            if isinstance(data, str):
                return cast(type[SupportsFromString[..., object]], cls).fromstring(
                    data, *args, **kwargs
                )
            return cast(type[SupportsFromBytes[..., object]], cls).frombytes(data, *args, **kwargs)
        except ValueError as error:
            error.add_note(f'While reading {file!s}.')
            raise

    @classmethod
    def frombytes[**P, T](
        cls: type[SupportsFromString[P, T]], data: bytes, /, *args: P.args, **kwargs: P.kwargs
    ) -> T:
        """Decode UTF-8 and forward the parser options to fromstring()."""
        return cls.fromstring(data.decode('utf-8'), *args, **kwargs)

    @overload
    def write(
        self: SupportsToString,
        file: StrPath,
        encoding: str | None = None,
        newline: str | None = None,
    ) -> int: ...

    @overload
    def write(self: SupportsToString, file: IO[bytes], encoding: str | None = None) -> int: ...

    @overload
    def write(self: SupportsToString, file: IO[str]) -> int: ...

    def write(self: SupportsToString, file: AnyFile, *args, **kwargs) -> int:
        """Write serialized text and return the destination's write count."""
        return write_text(file, self.tostring(), *args, **kwargs)
