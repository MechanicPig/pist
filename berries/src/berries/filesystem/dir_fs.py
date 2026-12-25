"""Local directory filesystems."""

from pathlib import Path
lazy from types import TracebackType
lazy from typing import Self

lazy from berries.types import StrPath


class DirFileSystem:
    """A local directory with a native pathlib root."""

    def __init__(self, root: StrPath) -> None:
        self._root = Path(root)

    def __repr__(self) -> str:
        return f'{type(self).__name__}({str(self.root)!r})'

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        """Release the filesystem's resources, if any."""

    @property
    def root(self) -> Path:
        return self._root
