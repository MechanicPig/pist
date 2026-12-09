"""Dialog data types and multilingual merging."""

from collections.abc import Iterable, Mapping
from typing import Annotated

from collex import CaseFoldDict, FrozenCaseFoldDict
from pydantic import PlainSerializer, ValidateAs

type Dialog = CaseFoldDict[str]
type FrozenDialog = Annotated[
    FrozenCaseFoldDict[str],
    ValidateAs(dict[str, str], FrozenCaseFoldDict),
    PlainSerializer(dict, return_type=dict[str, str]),
]
type Catalog = dict[str, Dialog]
type FrozenCatalog = frozendict[str, FrozenDialog]


def merge(
    sources: Iterable[Mapping[str, Mapping[str, str]]],
    *,
    base: Mapping[str, Mapping[str, str]] | None = None,
) -> Catalog:
    """Copy the base entries and apply sources in caller-supplied override order."""
    merged = {lang: CaseFoldDict(entries) for lang, entries in (base or {}).items()}
    for source in sources:
        for lang, entries in source.items():
            current = merged.get(lang)
            if current is None:
                current = CaseFoldDict()
                merged[lang] = current
            current.update(entries)
    return merged
