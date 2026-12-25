"""Explicit handling of fields outside a supported save schema."""

import warnings
from contextlib import contextmanager
from contextvars import ContextVar
lazy from collections.abc import Generator

_warn_unknown = ContextVar('warn_unknown', default=False)


@contextmanager
def unknown_fields_context(warn: bool) -> Generator[None]:
    """Warn and discard unknown fields when true, or reject them when false.

    Lazy sessions use the context active when their XML is decoded.
    """
    if not isinstance(warn, bool):
        raise TypeError('warn must be a bool.')
    with _warn_unknown.set(warn):
        yield


class UnknownSaveFieldError(ValueError):
    """A save contains a field outside the supported schema."""

    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(f'Unknown save field {path!r}.')


class UnknownSaveFieldWarning(UserWarning):
    """An unknown field was ignored and will not be included in output."""

    def __init__(self, path: str) -> None:
        self.path = path
        super().__init__(f'Unknown save field {path!r}; it will be omitted from output.')


def report_unknown_field(path: str) -> None:
    """Raise or warn for one unknown field at its full save path."""
    if not _warn_unknown.get():
        raise UnknownSaveFieldError(path)
    warnings.warn(UnknownSaveFieldWarning(path), stacklevel=2)
