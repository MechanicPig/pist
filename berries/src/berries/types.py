"""Shared type aliases for paths and file objects."""

lazy import os
lazy from typing import IO

type StrPath = str | os.PathLike[str]
type TextFile = StrPath | IO[str]
type BinaryFile = StrPath | IO[bytes]
type AnyFile = StrPath | IO[str] | IO[bytes]
