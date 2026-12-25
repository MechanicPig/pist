"""Lexical paths across explicit filesystem boundaries."""

from dataclasses import dataclass
from pathlib import PurePath
from typing import overload
lazy from collections.abc import Iterable

lazy from berries.types import StrPath


@dataclass(frozen=True, slots=True)
class CompositePath:
    """A container's location and a path relative to the root inside it.

    Each layer retains its own path syntax and equality rules. The boundary is
    explicit, never inferred from a suffix. The display spelling is not an OS
    path or a serialization format. No open filesystem or member view is kept.
    """

    outer: PurePath | CompositePath
    inner: PurePath

    def __post_init__(self) -> None:
        if not isinstance(self.outer, (PurePath, CompositePath)) or not isinstance(
            self.inner, PurePath
        ):
            raise TypeError('Composite paths require explicit path objects')
        if self.inner.anchor or '..' in self.inner.parts:
            raise ValueError(f'Expected a path inside the container: {self.inner!r}')

    def __str__(self) -> str:
        member = str(self.inner) if self.inner.parts else ''
        return f'{self.outer}!/{member}'

    @property
    def name(self) -> str:
        return self.inner.name if self.inner.parts else self.outer.name

    @property
    def stem(self) -> str:
        return self.inner.stem if self.inner.parts else self.outer.stem

    @property
    def suffix(self) -> str:
        return self.inner.suffix if self.inner.parts else self.outer.suffix

    @property
    def parent(self) -> PurePath | CompositePath:
        """At a container root, step back into its enclosing directory."""
        if not self.inner.parts:
            return self.outer.parent
        return CompositePath(self.outer, self.inner.parent)

    def with_name(self, name: str) -> CompositePath:
        if not self.inner.parts:
            return CompositePath(self.outer.with_name(name), self.inner)
        return CompositePath(self.outer, self.inner.with_name(name))

    def with_suffix(self, suffix: str) -> CompositePath:
        if not self.inner.parts:
            return CompositePath(self.outer.with_suffix(suffix), self.inner)
        return CompositePath(self.outer, self.inner.with_suffix(suffix))

    def is_absolute(self) -> bool:
        return self.outer.is_absolute()

    def joinpath(self, *parts: StrPath | CompositePath) -> CompositePath:
        """Join consecutive segments in one batch per container layer."""
        path: CompositePath = self
        pending: list[StrPath] = []
        for part in parts:
            if isinstance(part, CompositePath):
                path = _join_composite(path, part, pending)
                pending.clear()
            else:
                pending.append(part)
        if pending:
            return CompositePath(path.outer, path.inner.joinpath(*pending))
        return path

    def __truediv__(self, part: StrPath | CompositePath) -> CompositePath:
        return self.joinpath(part)

    def __rtruediv__(self, base: PurePath | CompositePath) -> CompositePath:
        if not isinstance(base, (PurePath, CompositePath)):
            return NotImplemented
        return _join_composite(base, self)

    @overload
    def relative_to(self, other: PurePath) -> CompositePath: ...

    @overload
    def relative_to(self, other: CompositePath) -> PurePath | CompositePath: ...

    def relative_to(self, other: PurePath | CompositePath) -> PurePath | CompositePath:
        """Remove an ancestor, returning a plain path when no boundary remains."""
        if isinstance(other, PurePath):
            return CompositePath(self.outer.relative_to(other), self.inner)
        if not isinstance(other, CompositePath):
            raise TypeError('Expected a pure or composite path')
        if self.outer == other.outer:
            return self.inner.relative_to(other.inner)
        if isinstance(self.outer, CompositePath):
            return CompositePath(self.outer.relative_to(other), self.inner)
        raise ValueError(f'{other!r} is not an ancestor of {self!r}')

    def is_relative_to(self, other: PurePath | CompositePath) -> bool:
        try:
            self.relative_to(other)
        except ValueError:
            return False
        return True


def _join_composite(
    base: PurePath | CompositePath, part: CompositePath, pending: Iterable[StrPath] = ()
) -> CompositePath:
    """Join pending segments and the outermost container name before rebuilding boundaries."""
    if isinstance(part.outer, CompositePath):
        outer = _join_composite(base, part.outer, pending)
    else:
        prefix = base.inner if isinstance(base, CompositePath) else base
        if part.outer.anchor or part.outer.parser is not prefix.parser:
            raise ValueError(f'Cannot join {part.outer!r} onto {base!r}')
        outer = prefix.joinpath(*pending, part.outer)
        if isinstance(base, CompositePath):
            outer = CompositePath(base.outer, outer)
    return CompositePath(outer, part.inner)
