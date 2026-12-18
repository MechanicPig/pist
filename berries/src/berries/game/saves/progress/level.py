"""Complete AreaStats values and exact, optionally unresolved Level identities."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Self

from lxml import etree
from pydantic import TypeAdapter

from berries.game.levels import LevelSide
from berries.game.saves.codecs import values as values_codec
from berries.game.saves.codecs.xml import fields as xml_fields
from berries.game.saves.codecs.xml import schema, tree
from berries.game.saves.errors import BadProgressSave, UnresolvedLevelIdentityError
from berries.game.vanilla import VANILLA_SIDS

from .map import MapProgress

_ID = TypeAdapter(values_codec.SaveInt)


def campaign_name(sid: str) -> str:
    """Return Everest's exact LevelSet prefix without path normalization."""
    if not sid:
        raise ValueError('A progress SID must not be empty.')
    return sid.rpartition('/')[0]


def _read_area(
    root: etree.Element, *, strict: bool, path: str
) -> tuple[int, bool, list[MapProgress]]:
    schema.validate_element(
        root, attributes={'ID', 'SID', 'Cassette'}, children={'Modes'}, path=path
    )
    with tree.reading(f'{path}.@ID'):
        level_id = _ID.validate_python(root.get('ID', '0'))
    with tree.reading(f'{path}.@Cassette'):
        cassette = values_codec.parse_bool(root.get('Cassette', 'false'))
    with tree.reading(f'{path}.Modes'):
        modes = tree.child(root, 'Modes')
    if strict and modes is None:
        raise BadProgressSave(f'Missing Modes at {path!r}; expected three entries.')
    if strict and modes is not None and tree.is_nil(modes):
        raise BadProgressSave(f'Nil Modes at {path!r}; expected three entries.')
    if modes is None or tree.is_nil(modes):
        # A missing/nil non-nullable Modes array keeps the constructor defaults.
        if modes is not None:
            schema.validate_element(modes, children={'AreaModeStats'}, path=f'{path}.Modes')
        return level_id, cassette, [MapProgress() for _ in LevelSide]
    nodes = tuple(schema.members(modes, 'AreaModeStats', path=f'{path}.Modes'))
    if strict and len(nodes) != len(LevelSide):
        raise BadProgressSave(f'Expected three A/B/C entries at {path!r}.')
    maps = [
        MapProgress.from_xml(node, strict=strict, path=f'{path}.Modes[{i}]')
        for i, node in enumerate(nodes)
    ]
    return level_id, cassette, maps


class LevelProgress:
    """One resolved SID with its stored numeric ID, cassette and positional maps."""

    def __init__(
        self,
        sid: str,
        maps: Iterable[MapProgress] | None = None,
        *,
        cassette: bool = False,
        id: int = 0,
    ) -> None:
        if not sid:
            raise ValueError('A progress SID must not be empty.')
        self._sid = sid
        self.id = id
        self.cassette = cassette
        self.maps = [MapProgress() for _ in LevelSide] if maps is None else list(maps)

    @property
    def sid(self) -> str:
        return self._sid

    def reset(self) -> None:
        self.cassette = False
        for progress in self.maps:
            progress.reset()

    @classmethod
    def from_xml(
        cls,
        root: etree.Element,
        *,
        vanilla: bool = False,
        strict: bool = True,
        path: str = 'AreaStats',
    ) -> Self:
        sid = root.get('SID')
        if sid is None and vanilla:
            with tree.reading(f'{path}.@ID'):
                level_id = root.get('ID')
                if level_id is None:
                    raise ValueError('Missing original-game AreaStats/ID.')
                parsed_id = values_codec.parse_count(level_id)
            sid = VANILLA_SIDS[parsed_id] if parsed_id < len(VANILLA_SIDS) else None
        if not sid:
            raise UnresolvedLevelIdentityError(f'Unresolved Level identity at {path!r}.')
        level_id, cassette, maps = _read_area(root, strict=strict, path=path)
        return cls(sid, maps, cassette=cassette, id=level_id)

    def _validate_maps(self) -> None:
        if len(self.maps) != len(LevelSide):
            raise BadProgressSave(
                f'Expected three A/B/C entries for {self.sid!r}; got {len(self.maps)}.'
            )

    def to_xml(self) -> etree.Element:
        self._validate_maps()
        root = etree.Element(
            'AreaStats',
            ID=str(_ID.validate_python(self.id)),
            Cassette=str(values_codec.STRICT_BOOL_ADAPTER.validate_python(self.cassette)).lower(),
            SID=self.sid,
        )
        modes = etree.SubElement(root, 'Modes')
        for progress in self.maps:
            modes.append(progress.to_xml())
        return root

    def validate_output(self, *, sides: tuple[LevelSide, ...] = tuple(LevelSide)) -> None:
        """Check chapter structure and selected values without encoding or replacing Maps."""
        self._validate_maps()
        _ = xml_fields.XML_TEXT_ADAPTER.validate_python(self.sid)
        _ = _ID.validate_python(self.id)
        _ = values_codec.STRICT_BOOL_ADAPTER.validate_python(self.cassette)
        for side in sides:
            self.maps[side].validate_output()

    def tostring(self) -> str:
        return etree.tostring(self.to_xml(), encoding='unicode')

    def __eq__(self, other: object) -> bool:
        """Compare identity fields and ordered map values."""
        if not isinstance(other, LevelProgress) or type(self) is not type(other):
            return NotImplemented
        return (self.sid, self.id, self.cassette, self.maps) == (
            other.sid,
            other.id,
            other.cassette,
            other.maps,
        )


@dataclass
class UnresolvedLevelProgress:
    """Inspectable AreaStats with no resolvable SID, excluded from SID indexes.

    Repair by constructing a resolved Level using resolve(), adding it to its
    correct Campaign, and removing this entry from unresolved_levels. No XML
    fragment or synthetic SID is used to hide an unresolved numeric identity.
    """

    id: int = 0
    cassette: bool = False
    maps: list[MapProgress] = field(default_factory=lambda: [MapProgress() for _ in LevelSide])

    def reset(self) -> None:
        """Reset known progress, retaining the unresolved identity and Modes structure."""
        self.cassette = False
        for progress in self.maps:
            progress.reset()

    @classmethod
    def from_xml(
        cls,
        root: etree.Element,
        *,
        strict: bool = False,
        path: str = 'AreaStats',
    ) -> Self:
        level_id, cassette, maps = _read_area(root, strict=strict, path=path)
        return cls(level_id, cassette, maps)

    def resolve(self, sid: str) -> LevelProgress:
        """Return resolved progress sharing the existing map values, without removing this entry."""
        return LevelProgress(sid, self.maps, cassette=self.cassette, id=self.id)
