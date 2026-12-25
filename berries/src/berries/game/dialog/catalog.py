"""Lazy multilingual Dialog views and eager merging of editable data."""

from collections.abc import Mapping
from contextlib import nullcontext
from functools import cached_property
lazy from collections.abc import Callable, Collection, Iterable, Iterator
lazy from contextlib import AbstractContextManager
lazy from pathlib import PurePath
lazy from typing import Self

from collex import CaseFoldDict, FrozenCaseFoldDict

import berries.filesystem as fs

from .loader import (
    DialogReadError,
    clean_all,
    iter_lang_files,
    normalize_all,
    read_definitions,
    resolve_all,
)
from .types import FrozenDialog
lazy from .types import Dialog, DialogDefinitions, DialogEntries

type _OpenFiles = Callable[[], AbstractContextManager[Iterable[fs.ReadableFile]]]


class _Source:
    """Raw definitions shared across views, never evaluated against another source."""

    def __init__(
        self,
        open_files: _OpenFiles | None,
        encoding: str = 'utf-8-sig',
        *,
        raw: dict[str, DialogEntries] | None = None,
    ) -> None:
        self.open_files = open_files
        self.encoding = encoding
        self.raw = raw if raw is not None else {}
        self.files: dict[str, list[PurePath | fs.CompositePath]] | None = None

    def languages(self) -> Collection[str]:
        if self.open_files is None:
            return self.raw
        if self.files is None:
            self.load(set())
        assert self.files is not None
        return self.files

    def load(self, wanted: Collection[str] | None) -> None:
        # An empty selection discovers names only. None requests every language.
        if self.open_files is None:
            return
        if self.files is not None:
            missing = set(self.files)
            missing.difference_update(self.raw)
            if wanted is not None:
                missing.intersection_update(wanted)
            if not missing:
                return
            wanted = missing
        with self.open_files() as files:
            available = list(iter_lang_files(files))
            locations: dict[str, list[PurePath | fs.CompositePath]] = {}
            for lang, path in available:
                locations.setdefault(lang, []).append(fs.location(path))
            if self.files is not None and wanted is not None:
                for lang in wanted:
                    for original in self.files[lang]:
                        if original not in locations.get(lang, ()):
                            cause = FileNotFoundError(str(original))
                            raise DialogReadError(original, cause) from cause
            selected = (
                (lang, path) for lang, path in available if wanted is None or lang in wanted
            )
            definitions = read_definitions(selected, self.encoding)
        if self.files is None:
            self.files = locations
        self.raw.update(definitions)


class Catalog(Mapping[str, FrozenDialog]):
    """Read-only, language-lazy Dialog. Sources are applied in registration order.

    Files passed directly must stay readable. Use from_opener for sources that
    require a session. Merged views share raw inputs but evaluate independently.
    """

    def __init__(
        self, files: Iterable[fs.ReadableFile] = (), *, encoding: str = 'utf-8-sig'
    ) -> None:
        paths = tuple(files)
        self._sources: tuple[_Source, ...] = (
            (_Source(lambda: nullcontext(paths), encoding),) if paths else ()
        )
        self._cache: dict[str, FrozenDialog] = {}

    @classmethod
    def from_opener(cls, open_files: _OpenFiles, *, encoding: str = 'utf-8-sig') -> Self:
        """Borrow a fresh batch of files for discovery or a cache miss."""
        catalog = cls()
        catalog._sources = (_Source(open_files, encoding),)
        return catalog

    @classmethod
    def from_raw(cls, data: DialogDefinitions) -> Self:
        """Snapshot already parsed definitions, deferring evaluation until lookup."""
        raw: dict[str, DialogEntries] = {
            lang: entries
            if isinstance(entries, FrozenCaseFoldDict)
            else FrozenCaseFoldDict(entries)
            for lang, entries in data.items()
        }
        catalog = cls()
        catalog._sources = (_Source(None, raw=raw),)
        return catalog

    @classmethod
    def merge(cls, catalogs: Iterable[Catalog]) -> Self:
        """Combine sources without opening files or reusing evaluated values."""
        merged = cls()
        sources: list[_Source] = []
        for catalog in catalogs:
            sources.extend(catalog._sources)  # noqa: SLF001
        merged._sources = tuple(sources)
        return merged

    @cached_property
    def _languages(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(lang for source in self._sources for lang in source.languages()))

    def __iter__(self) -> Iterator[str]:
        return iter(self._languages)

    def __len__(self) -> int:
        return len(self._languages)

    def __contains__(self, key: object) -> bool:
        return key in self._languages

    def __getitem__(self, lang: str) -> FrozenDialog:
        if lang not in self._cache:
            if '_languages' in vars(self) and lang not in self:
                raise KeyError(lang)
            self.preload((lang,))
        return self._cache[lang]

    def preload(self, languages: Iterable[str] | None = None) -> None:
        """Load requested languages together once per source, ignoring absent ones."""
        wanted = None
        if languages is not None:
            wanted = set(languages)
            wanted.difference_update(self._cache)
            if not wanted:
                return
        for source in self._sources:
            source.load(wanted)
        for lang in self:
            if lang in self._cache or (wanted is not None and lang not in wanted):
                continue
            entries: Dialog = CaseFoldDict()
            for source in self._sources:
                if lang in source.raw:
                    entries.update(source.raw[lang])
            normalize_all(entries)
            resolve_all(entries)
            clean_all(entries)
            self._cache[lang] = FrozenCaseFoldDict(entries)


def merge(
    sources: Iterable[DialogDefinitions],
    *,
    base: DialogDefinitions | None = None,
) -> dict[str, Dialog]:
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
