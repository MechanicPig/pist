"""Numeric game, loader and Mod versions with Everest compatibility rules."""

import re
from typing import cast, final, overload

_VERSION_COMPONENT = re.compile(r'\s*\+?[0-9]+\s*', re.ASCII)
_MAX_VERSION_COMPONENT = 2**31 - 1

type _VersionNumbers = tuple[int, int, int, int]


def _parse_components(value: str) -> tuple[int, ...]:
    """Parse the numeric prefix that Everest passes to ``System.Version``."""
    components = value.partition('-')[0].split('.')
    if not 2 <= len(components) <= 4 or not all(map(_VERSION_COMPONENT.fullmatch, components)):
        raise ValueError('must contain two to four dot-separated decimal integer components')
    return tuple(int(part.strip().lstrip('+0') or '0') for part in components)


def _version_numbers(parts: tuple[object, ...]) -> _VersionNumbers:
    """Validate System.Version components and pad omitted fields with -1."""
    for part in parts:
        if type(part) is not int:
            raise TypeError('version components must be integers')
        if part < 0:
            raise ValueError('version components must be nonnegative')
        if part > _MAX_VERSION_COMPONENT:
            raise ValueError('components must not exceed System.Int32.MaxValue')
    if not 2 <= len(parts) <= 4:
        raise ValueError('expected two to four version components')
    return cast(_VersionNumbers, parts + (-1,) * (4 - len(parts)))


@final
class Version:
    """An Everest version with numeric equality and the original spelling in ``text``."""

    __slots__ = ('_numbers', '_raw')

    @overload
    def __new__(
        cls, major: int, minor: int, build: int = ..., revision: int = ..., /
    ) -> Version: ...

    @overload
    def __new__(cls, text: str, /) -> Version: ...

    @overload
    def __new__(cls, version: Version, /) -> Version: ...

    def __new__(cls, *args: int | str | Version) -> Version:
        """Create a version from two to four integers or text, or reuse an existing version."""
        match args:
            case (Version() as version,):
                return version
            case (str() as text,):
                # Keep the string payload even when a subclass overrides __str__ or __repr__.
                raw = str.__str__(text)
                parts = _parse_components(raw)
            case _:
                raw = None
                parts = args

        self = super().__new__(cls)
        self._numbers = _version_numbers(parts)
        self._raw = raw
        return self

    def __copy__(self) -> Version:
        return self

    def __deepcopy__(self, memo: dict[int, object]) -> Version:
        return self

    def _constructor_args(self) -> tuple[str] | tuple[int, ...]:
        if self._raw is not None:
            return (self._raw,)
        return tuple(part for part in self._numbers if part != -1)

    def __getnewargs__(self) -> tuple[str] | tuple[int, ...]:
        return self._constructor_args()

    def as_tuple(self) -> _VersionNumbers:
        """Return four components, using -1 for omitted build and revision."""
        return self._numbers

    @property
    def text(self) -> str:
        """Return the original version text or the numeric spelling for integer inputs."""
        return self._raw if self._raw is not None else str(self)

    @property
    def major(self) -> int:
        return self._numbers[0]

    @property
    def minor(self) -> int:
        return self._numbers[1]

    @property
    def build(self) -> int:
        """Return the build number or -1 if omitted."""
        return self._numbers[2]

    @property
    def revision(self) -> int:
        """Return the revision number or -1 if omitted."""
        return self._numbers[3]

    def is_compatible_with(self, required: Version) -> bool:
        """Return whether this installed version satisfies one Everest dependency."""
        if self.major == 0 and self.minor == 0:
            return True
        return self.major == required.major and self._numbers >= required._numbers

    def __str__(self) -> str:
        return '.'.join(str(part) for part in self._numbers if part != -1)

    def __repr__(self) -> str:
        args = ', '.join(map(repr, self._constructor_args()))
        return f'{type(self).__name__}({args})'

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._numbers == other._numbers

    def __hash__(self) -> int:
        return hash(self._numbers)


DUMMY_VERSION = Version('0.0.0-dummy')
