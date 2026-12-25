"""Single-language Dialog values and read-only multilingual mappings."""

lazy from collections.abc import Mapping
lazy from typing import Annotated

lazy from collex import CaseFoldDict, FrozenCaseFoldDict
lazy from pydantic import PlainSerializer, ValidateAs

type Dialog = CaseFoldDict[str]
type FrozenDialog = Annotated[
    FrozenCaseFoldDict[str],
    ValidateAs(dict[str, str], FrozenCaseFoldDict),
    PlainSerializer(dict, return_type=dict[str, str]),
]
type DialogEntries = Mapping[str, str]
"""Text for one language, indexed by Dialog key."""

type DialogDefinitions = Mapping[str, DialogEntries]
"""Definitions indexed by language code and then by Dialog key, before merging."""
