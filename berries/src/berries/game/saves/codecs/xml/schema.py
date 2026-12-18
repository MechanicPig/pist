"""Schema checks and temporary XML collection adapters for save value models."""

from collections.abc import Iterator
from collections.abc import Set as AbstractSet

from lxml import etree

from berries.game.saves.unknown import report_unknown_field

from . import fields as xml_fields
from . import tree

_EMPTY: frozenset[str] = frozenset()


def validate_element(
    node: etree.Element,
    *,
    attributes: AbstractSet[str] = _EMPTY,
    children: AbstractSet[str] = _EMPTY,
    path: str,
) -> None:
    for name in node.attrib:
        if name not in attributes and name != f'{{{tree.XSI}}}nil':
            report_unknown_field(f'{path}.@{name}')
    for child in node:
        if isinstance(child.tag, str) and child.tag not in children:
            report_unknown_field(f'{path}.{child.tag}')


def members(
    group: etree.Element | None,
    name: str,
    *,
    path: str,
) -> Iterator[etree.Element]:
    if group is None:
        return
    validate_element(group, children={name}, path=path)
    if not tree.is_nil(group):
        yield from group.iterchildren(name)


def strings(group: etree.Element | None, *, path: str) -> list[str]:
    if group is None:
        return []
    return xml_fields.StringItems.from_xml(group, path=path).values
