"""The in-memory map tree and its document-level entry points."""

from dataclasses import dataclass, replace
lazy from collections.abc import Callable, Iterator, Mapping, Sequence
lazy from typing import Self

from berries.file_io import read_binary, write_binary
lazy from berries.types import BinaryFile

type NumericAttrValue = int | float
type AttrValue = bool | NumericAttrValue | str


@dataclass(frozen=True, slots=True)
class MapElement:
    """One BinaryPacker element with typed attributes and child elements."""

    name: str
    attrs: Mapping[str, AttrValue]
    children: Sequence[MapElement]

    def child(self, name: str) -> MapElement | None:
        """Return the first direct child with this exact name, if present."""
        for child in self.children:
            if child.name == name:
                return child
        return None

    def walk(self) -> Iterator[MapElement]:
        """Yield this element and every descendant in depth-first order."""
        pending: list[Iterator[MapElement]] = [iter((self,))]
        while pending:
            element = next(pending[-1], None)
            if element is None:
                pending.pop()
            else:
                yield element
                pending.append(iter(element.children))

    def transform(self, visit: MapTransform, /) -> MapElement | None:
        """Visit children before their parent and rebuild only changed branches.

        The visitor receives the current element and its original ancestors in
        root-to-parent order. The element already has its transformed children.
        Return it unchanged, return a replacement, or return None to remove it.
        Children added by the visitor are not visited in the same pass.
        """
        pending: list[tuple[MapElement, Iterator[MapElement], list[MapElement]]] = [
            (self, iter(self.children), [])
        ]
        while True:
            element, children, transformed = pending[-1]
            child = next(children, None)
            if child is not None:
                pending.append((child, iter(child.children), []))
                continue

            pending.pop()
            if len(transformed) != len(element.children) or any(
                old is not new for old, new in zip(element.children, transformed, strict=True)
            ):
                element = replace(element, children=tuple(transformed))
            result = visit(element, tuple(ancestor for ancestor, _, _ in pending))
            if not pending:
                return result
            if result is not None:
                pending[-1][2].append(result)


type MapTransform = Callable[[MapElement, tuple[MapElement, ...]], MapElement | None]
type RoomConflictResolver = Callable[[MapElement, MapElement], MapElement]


def named_room(element: MapElement) -> str | None:
    if element.name == 'level':
        name = element.attrs.get('name')
        return name if isinstance(name, str) else None
    return None


@dataclass(frozen=True)
class MapData:
    """A complete map tree, independent of its source and destination."""

    package: str
    root: MapElement

    def transform(self, visit: MapTransform, /) -> Self:
        """Transform the map tree, sharing unchanged branches with this map."""
        root = self.root.transform(visit)
        if root is None:
            raise ValueError('Cannot remove the root of a map.')
        return self if root is self.root else replace(self, root=root)

    def iter_rooms(self) -> Iterator[MapElement]:
        """Yield rooms from the first levels node in file order."""
        from .binary.reader import validate_room_tag

        if (rooms := self.root.child('levels')) is not None:
            for room in rooms.children:
                validate_room_tag(room.name)
                yield room

    @classmethod
    def from_bin(
        cls,
        data: bytes,
        /,
        *,
        allow_trailing: bool = False,
        max_depth: int | None = None,
        on_conflict: RoomConflictResolver | None = None,
    ) -> Self:
        """Decode a complete map. Duplicate room names keep the first room by default."""
        from .binary.reader import BinReader, resolve_rooms

        package, root = BinReader(data, max_depth=max_depth).read_map(allow_trailing=allow_trailing)
        return cls(package, resolve_rooms(root, on_conflict))

    def to_bin(self, *, max_depth: int | None = None) -> bytes:
        """Encode a complete map for the game's BinaryPacker reader."""
        from .binary.writer import encode_map

        return encode_map(self, max_depth=max_depth)

    @classmethod
    def read(
        cls,
        file: BinaryFile,
        /,
        *,
        allow_trailing: bool = False,
        max_depth: int | None = None,
        on_conflict: RoomConflictResolver | None = None,
    ) -> Self:
        """Read a path or consume a borrowed binary stream from its current position."""
        return cls.from_bin(
            read_binary(file),
            allow_trailing=allow_trailing,
            max_depth=max_depth,
            on_conflict=on_conflict,
        )

    def write(self, file: BinaryFile, /, *, max_depth: int | None = None) -> None:
        """Encode fully before writing to a path or borrowed binary stream."""
        write_binary(file, self.to_bin(max_depth=max_depth))
