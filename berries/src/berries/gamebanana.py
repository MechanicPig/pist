"""Asynchronous GameBanana metadata lookup through the WEGFan mirror."""

import asyncio
import math
from contextlib import asynccontextmanager
from time import monotonic
lazy from collections.abc import AsyncGenerator, Callable
lazy from datetime import datetime
lazy from types import TracebackType
lazy from typing import Self

from aiohttp import ClientError, ClientSession, ClientTimeout
from pydantic import AliasChoices, BaseModel, Field

WEGFAN_API_URL = 'https://celeste.weg.fan/api/v2/'
SEARCH_SIZE = 100
REQUEST_TIMEOUT = ClientTimeout(total=20)
CACHE_TTL = 300.0
MAX_CACHE_ENTRIES = 256


class GameBananaAuthor(BaseModel, frozen=True):
    """One author listed in a GameBanana credit group."""

    name: str
    role: str = ''
    url: str = ''


class GameBananaCredit(BaseModel, frozen=True):
    """One GameBanana credit group mirrored by WEGFan."""

    group_name: str = Field(validation_alias=AliasChoices('groupName', 'group_name'))
    authors: tuple[GameBananaAuthor, ...] = ()


class GameBananaModule(BaseModel, frozen=True):
    """One Everest module reported by the mirror for a submission file."""

    name: str


class GameBananaFile(BaseModel, frozen=True, validate_by_name=True, serialize_by_alias=True):
    """One downloadable file attached to a GameBanana submission."""

    modules: tuple[GameBananaModule, ...] = Field(
        default=(), validation_alias='mods', serialization_alias='mods'
    )


class GameBananaSubmission(BaseModel, frozen=True):
    """GameBanana submission metadata obtained through the WEGFan mirror."""

    name: str
    submitter: str
    page_url: str | None = Field(default=None, validation_alias='pageUrl')
    latest_update_added_time: datetime = Field(validation_alias='latestUpdateAddedTime')
    description: str = ''
    credits: tuple[GameBananaCredit, ...] = ()
    files: tuple[GameBananaFile, ...] = ()

    @property
    def authors(self) -> tuple[str, ...]:
        """Return all distinct Credit author names in their listed order."""
        return tuple(
            dict.fromkeys(author.name for credit in self.credits for author in credit.authors)
        )

    def contains_module(self, module_name: str) -> bool:
        """Return whether a submission file contains the exact Everest module name."""
        return any(module.name == module_name for file in self.files for module in file.modules)


class _SearchData(BaseModel, frozen=True):
    """The paginated data envelope returned by WEGFan submission search."""

    content: tuple[GameBananaSubmission, ...] = ()


class _SearchResp(BaseModel, frozen=True):
    """Top-level WEGFan submission-search response."""

    data: _SearchData


class GameBananaLookupError(RuntimeError):
    """A public GameBanana metadata lookup could not be completed."""


class GameBananaClient:
    """Look up submissions containing a named Everest module."""

    def __init__(
        self,
        *,
        cache_ttl: float = CACHE_TTL,
        on_cache_lookup: Callable[[bool], None] | None = None,
        on_request: Callable[[], None] | None = None,
    ) -> None:
        """Optionally observe whether a lookup hit the cache and when it attempts a request."""
        if not math.isfinite(cache_ttl) or cache_ttl < 0:
            raise ValueError('cache_ttl must be a finite non-negative duration.')
        self._cache_ttl = cache_ttl
        self._on_cache_lookup = on_cache_lookup
        self._on_request = on_request
        self._cache: dict[str, tuple[float, GameBananaSubmission | None]] = {}
        self._shared_session: ClientSession | None = None
        self._reuse_session = False
        self._session_lock = asyncio.Lock()

    async def __aenter__(self) -> Self:
        """Reuse HTTP connections during a group of metadata lookups."""
        if self._reuse_session:
            raise RuntimeError('GameBanana client is already in a session.')
        self._reuse_session = True
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close lookup connections and discard workflow-local cached metadata."""
        try:
            if self._shared_session is not None:
                await self._shared_session.close()
        finally:
            self._shared_session = None
            self._reuse_session = False
            self.clear_cache()

    def clear_cache(self, module_name: str | None = None) -> None:
        """Require a fresh lookup for one module or all previously queried modules."""
        if module_name is None:
            self._cache.clear()
        else:
            self._cache.pop(module_name, None)

    @asynccontextmanager
    async def _session_scope(self) -> AsyncGenerator[ClientSession]:
        if not self._reuse_session:
            async with ClientSession(base_url=WEGFAN_API_URL, timeout=REQUEST_TIMEOUT) as session:
                yield session
            return
        async with self._session_lock:
            if self._shared_session is None:
                self._shared_session = ClientSession(
                    base_url=WEGFAN_API_URL, timeout=REQUEST_TIMEOUT
                )
        yield self._shared_session

    async def lookup(self, module_name: str) -> GameBananaSubmission | None:
        """Return an exact match, caching successful results and absence for five minutes.

        ``cache_ttl=0`` disables caching; failures are never cached. Use ``clear_cache``
        to explicitly fetch fresh metadata before the configured duration expires.
        """
        cached = self._cache.get(module_name)
        if cached is not None and cached[0] > monotonic():
            if self._on_cache_lookup is not None:
                self._on_cache_lookup(True)
            return cached[1]
        if self._on_cache_lookup is not None:
            self._on_cache_lookup(False)
        if self._on_request is not None:
            self._on_request()
        try:
            async with (
                self._session_scope() as session,
                session.get(
                    'submission/search', params={'search': module_name, 'size': SEARCH_SIZE}
                ) as resp,
            ):
                resp.raise_for_status()
                content = await resp.read()
        except (TimeoutError, ClientError) as error:
            raise GameBananaLookupError('无法访问 WEGFan GameBanana 镜像。') from error
        try:
            results = _SearchResp.model_validate_json(content).data.content
        except ValueError as error:
            raise GameBananaLookupError('WEGFan 返回了无法识别的 GameBanana 数据。') from error
        matches = [result for result in results if result.contains_module(module_name)]
        if len(matches) > 1:
            raise GameBananaLookupError(
                f'找到多个包含 {module_name!r} 的 GameBanana 提交，无法自动选择。'
            )
        result = matches[0] if matches else None
        if self._cache_ttl:
            now = monotonic()
            self._cache = {key: value for key, value in self._cache.items() if value[0] > now}
            if len(self._cache) >= MAX_CACHE_ENTRIES:
                del self._cache[next(iter(self._cache))]
            self._cache[module_name] = (now + self._cache_ttl, result)
        return result
