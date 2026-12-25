"""In-memory save domain objects with one-shot encoding and decoding."""

lazy from typing import ClassVar

lazy from berries.types import TextFile

type SaveFile = TextFile


class ModSave:
    """Identify a mod save by the Everest module that owns it."""

    module_name: ClassVar[str]
