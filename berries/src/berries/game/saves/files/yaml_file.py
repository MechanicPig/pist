"""File access for YAML documents without retained nodes."""

from abc import abstractmethod
from collections.abc import Mapping
from typing import ClassVar, Self

import yaml
from yaml.nodes import MappingNode, Node

from berries.game.saves.codecs.yaml import nodes as yaml_nodes
from berries.game.saves.codecs.yaml import tags
from berries.game.saves.unknown import report_unknown_field
from berries.text_doc_io import TextDocIOMixin


class YamlFile(TextDocIOMixin):
    fields: ClassVar[frozenset[str]]

    def __init__(self) -> None:
        self._tags: tags.Tags = {}

    @classmethod
    def fromstring(cls, data: str, /) -> Self:
        return cls._from_yaml(data)

    @classmethod
    # The mixin's ParamSpec follows fromstring(); YAML adds a byte-only encoding option.
    def frombytes(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls, data: bytes, /, *, encoding: str | None = None
    ) -> Self:
        """Load YAML bytes, letting PyYAML detect the encoding by default."""
        return cls._from_yaml(data if encoding is None else data.decode(encoding))

    @classmethod
    def _from_yaml(cls, data: str | bytes) -> Self:
        result = cls()
        root = yaml_nodes.compose(data)
        # compose never constructs objects, including for unknown/custom tags. Scalar
        # text and tags survive unchanged; numeric-looking SID/room keys stay verbatim.
        if not isinstance(root, MappingNode):
            raise ValueError('Expected a save YAML mapping.')  # noqa: TRY004 - invalid file shape
        entries = yaml_nodes.mapping(root)
        unknown = [name for name in entries if name not in result.fields]
        for name in unknown:
            report_unknown_field(f'{cls.__name__}.{name}')
            del entries[name]
        # Every explicit YAML tag uses '!'. Normal game output needs no second
        # tree walk; tagged inputs retain only sparse tag/type/path metadata.
        tagged = b'!' in data if isinstance(data, bytes) else '!' in data
        if tagged:
            if unknown:
                root = MappingNode(
                    root.tag,
                    [
                        (key, value)
                        for key, value in root.value
                        if yaml_nodes.scalar(key) in entries
                    ],
                )
            result._tags = tags.capture(root)
        result._read_root(entries)
        return result

    @abstractmethod
    def _read_root(self, entries: Mapping[str, Node]) -> None: ...

    def _dump(self, root: MappingNode) -> str:
        return yaml.serialize(tags.restore(root, self._tags))

    @abstractmethod
    def tostring(self) -> str: ...
