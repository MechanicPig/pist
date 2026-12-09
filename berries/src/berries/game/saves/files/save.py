"""In-memory save domain objects with one-shot encoding and decoding."""

from typing import ClassVar

from berries.file_io import TextFile

type SaveFile = TextFile


class ModSave:
    """Identify a per-Mod save by its Everest module name."""

    mod_name: ClassVar[str]
