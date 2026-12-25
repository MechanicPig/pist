"""Rename Dialog definitions and references without resolving them."""

from collex import CaseFoldDict
lazy from collex import CaseFoldMapping
lazy from regex import Match

from ._syntax import REFERENCE, SETTINGS, validate_definition_key
from .cst import Command, Document, PortraitDisplay, Reference, ValueLine
lazy from .cst import Entry
lazy from .types import Dialog


def rename(obj: Document | Dialog, old: str, new: str, /) -> None:
    """Rename one definition and its references."""
    rename_many(obj, CaseFoldDict([(old, new)]))


def rename_many(obj: Document | Dialog, repl: CaseFoldMapping[str], /) -> None:
    """Rename definitions and references simultaneously, including undefined references.

    For a document, visit only dialogue entries and the references in their values.
    Check new definition keys before applying any changes. References allow broader names.
    """
    if isinstance(obj, Document):
        _rename_doc(obj, repl)
    else:
        _rename_data(obj, repl)


def _rename_doc(doc: Document, repl: CaseFoldMapping[str], /) -> None:
    changes: list[tuple[Entry | Reference, str]] = []
    for entry in doc.body:
        if entry.key in SETTINGS:
            continue
        if (key := repl.get(entry.key)) is not None:
            validate_definition_key(key)
            changes.append((entry, key))
        for line in entry.value:
            if not isinstance(line, ValueLine):
                continue
            for part in line.parts:
                parts = part.parts if isinstance(part, (Command, PortraitDisplay)) else (part,)
                for item in parts:
                    if isinstance(item, Reference) and (key := repl.get(item.key)) is not None:
                        changes.append((item, key))
    for node, key in changes:
        node.key = key


def _rename_data(data: Dialog, repl: CaseFoldMapping[str], /) -> None:
    def rename_ref(match: Match[str]) -> str:
        key = repl.get(match['key'])
        if key is None:
            return match[0]
        return f'{{+{match["spacing"]}{key}}}'

    renamed: Dialog = CaseFoldDict()
    for key, value in data.items():
        if (target := repl.get(key)) is not None:
            validate_definition_key(target)
            key = target
        renamed[key] = REFERENCE.sub(rename_ref, value)
    data.clear()
    data.update(renamed)
