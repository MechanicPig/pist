"""One-shot I/O for paths and borrowed streams."""

from collections.abc import Callable
from contextlib import nullcontext
from os import PathLike
from types import FunctionType
from typing import IO, cast, overload

type StrPath = str | PathLike[str]
type TextFile = StrPath | IO[str]
type BinaryFile = StrPath | IO[bytes]
type AnyFile = StrPath | IO[str] | IO[bytes]


def _rename[T: FunctionType](name: str) -> Callable[[T], T]:
    def decorator(func: T) -> T:
        func.__qualname__ = name
        return func

    return decorator


def read_binary(file: BinaryFile) -> bytes:
    with open(file, 'rb') if isinstance(file, (str, PathLike)) else nullcontext(file) as fp:
        return fp.read()


def write_binary(file: BinaryFile, data: bytes) -> None:
    with open(file, 'wb') if isinstance(file, (str, PathLike)) else nullcontext(file) as fp:
        fp.write(data)


@_rename('read_text')
def _read_text_from_path(
    file: StrPath, encoding: str | None = None, newline: str | None = None
) -> str:
    with open(file, 'r', encoding='utf-8' if encoding is None else encoding, newline=newline) as fp:
        return fp.read()


@_rename('read_text')
def _read_text_from_string(data: str, /) -> str:
    return data


@_rename('read_text')
def _read_text_from_bytes(data: bytes, /, encoding: str | None = None) -> str:
    return data.decode('utf-8' if encoding is None else encoding)


@overload
def read_text(file: StrPath, encoding: str | None = None, newline: str | None = None) -> str: ...


@overload
def read_text(file: IO[str]) -> str: ...


@overload
def read_text(file: IO[bytes], encoding: str | None = None) -> str: ...


def read_text(file: AnyFile, *args, **kwargs) -> str:
    """Read text once, decoding paths and binary streams as UTF-8 by default."""
    if isinstance(file, (str, PathLike)):
        return _read_text_from_path(file, *args, **kwargs)
    data = file.read()
    if isinstance(data, str):
        return _read_text_from_string(data, *args, **kwargs)
    return _read_text_from_bytes(data, *args, **kwargs)


@_rename('write_text')
def _write_text_to_path(
    file: StrPath, data: str, encoding: str | None = None, newline: str | None = None
) -> int:
    with open(file, 'w', encoding='utf-8' if encoding is None else encoding, newline=newline) as fp:
        return fp.write(data)


@_rename('write_text')
def _write_text_to_text_io(file: IO[str], data: str) -> int:
    return file.write(data)


@_rename('write_text')
def _write_text_to_binary_io(file: IO[bytes], data: str, encoding: str | None = None) -> int:
    return file.write(data.encode('utf-8' if encoding is None else encoding))


@overload
def write_text(
    file: StrPath, data: str, encoding: str | None = None, newline: str | None = None
) -> int: ...


@overload
def write_text(file: IO[str], data: str) -> int: ...


@overload
def write_text(file: IO[bytes], data: str, encoding: str | None = None) -> int: ...


def write_text(file: AnyFile, data: str, *args, **kwargs) -> int:
    """Write text once, encoding paths and binary streams as UTF-8 by default."""
    if isinstance(file, (str, PathLike)):
        return _write_text_to_path(file, data, *args, **kwargs)
    elif hasattr(file, 'encoding'):
        return _write_text_to_text_io(cast(IO[str], file), data, *args, **kwargs)
    else:
        return _write_text_to_binary_io(cast(IO[bytes], file), data, *args, **kwargs)
