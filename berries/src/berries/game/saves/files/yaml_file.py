"""File access for YAML documents without retained nodes."""

from abc import abstractmethod
from typing import ClassVar, Self

import yaml
from pydantic import TypeAdapter
from yaml.nodes import MappingNode

from berries.game.saves.codecs.yaml import nodes as yaml_nodes
from berries.game.saves.codecs.yaml import tags
from berries.game.saves.unknown import UnknownFieldPolicy, validate_fields
from berries.text_doc_io import TextDocIOMixin

_UNKNOWN_POLICY = TypeAdapter(UnknownFieldPolicy)


class YamlFile(TextDocIOMixin):
    fields: ClassVar[frozenset[str]]

    def __init__(self) -> None:
        self._tags: tags.Tags = {}

    @classmethod
    def fromstring(cls, data: str, /, *, unknown: UnknownFieldPolicy = 'error') -> Self:
        return cls._from_yaml(data, unknown=unknown)

    @classmethod
    # The mixin's ParamSpec follows fromstring(); YAML adds a byte-only encoding option.
    def frombytes(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls, data: bytes, /, *, encoding: str | None = None, unknown: UnknownFieldPolicy = 'error'
    ) -> Self:
        """Load YAML bytes, letting PyYAML detect the encoding by default."""
        return cls._from_yaml(data if encoding is None else data.decode(encoding), unknown=unknown)

    @classmethod
    def _from_yaml(cls, data: str | bytes, *, unknown: UnknownFieldPolicy) -> Self:
        result = cls()
        unknown = _UNKNOWN_POLICY.validate_python(unknown)
        root = yaml_nodes.compose(data)
        # compose never constructs objects, including for unknown/custom tags. Scalar
        # text and tags survive unchanged; numeric-looking SID/room keys stay verbatim.
        if not isinstance(root, MappingNode):
            raise ValueError('Expected a save YAML mapping.')  # noqa: TRY004 - invalid file shape
        entries = yaml_nodes.mapping(root)
        validate_fields(entries, result.fields, path=cls.__name__, unknown=unknown)
        root = MappingNode(
            root.tag,
            [(key, value) for key, value in root.value if yaml_nodes.scalar(key) in result.fields],
        )
        # Every explicit YAML tag uses '!'. Normal game output needs no second
        # tree walk; tagged inputs retain only sparse tag/type/path metadata.
        tagged = b'!' in data if isinstance(data, bytes) else '!' in data
        result._tags = tags.capture(root) if tagged else {}
        result._read_root(root, unknown=unknown)
        return result

    @abstractmethod
    def _read_root(self, root: MappingNode, *, unknown: UnknownFieldPolicy = 'error') -> None: ...

    def _dump(self, root: MappingNode) -> str:
        return yaml.serialize(tags.restore(root, self._tags))

    @abstractmethod
    def tostring(self) -> str: ...
