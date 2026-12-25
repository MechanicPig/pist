"""Opt-in structured operation timings; applications configure the logging sink."""

from asyncio import CancelledError
from contextvars import ContextVar
from functools import wraps
from logging import INFO, getLogger
from time import perf_counter
from uuid import uuid4
lazy from collections.abc import Awaitable, Callable, Coroutine
lazy from contextvars import Token
lazy from types import TracebackType
lazy from typing import Self

type TimingValue = str | int | float | bool | None

LOGGER = getLogger('pist.timing')
_CURRENT: ContextVar[Measurement | None] = ContextVar('pist_measurement', default=None)


class Measurement:
    """Time one operation and correlate nested work, including worker threads."""

    def __init__(self, operation: str, *, min_ms: float = 0, **fields: TimingValue) -> None:
        self.operation = operation
        self.fields = fields
        self.outcome = 'ok'
        self.requests = 0
        self._token: Token[Measurement | None] | None = None
        self._parent: Measurement | None = None
        self._started = 0.0
        self._span_id = ''
        self._trace_id = ''
        self._min_ms = min_ms

    def __enter__(self) -> Self:
        if not LOGGER.isEnabledFor(INFO):
            return self
        self._parent = _CURRENT.get()
        self._span_id = uuid4().hex
        self._trace_id = self._parent._trace_id if self._parent is not None else self._span_id  # noqa: SLF001
        self._started = perf_counter()
        self._token = _CURRENT.set(self)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._token is None:
            return
        elapsed = perf_counter() - self._started
        _CURRENT.reset(self._token)
        if elapsed * 1000 < self._min_ms and exc_type is None and self.outcome == 'ok':
            return
        outcome = self.outcome
        if exc_type is not None:
            outcome = 'cancelled' if issubclass(exc_type, CancelledError) else 'error'
        event: dict[str, TimingValue] = {
            **self.fields,
            'elapsed_ms': round(elapsed * 1000, 3),
            'outcome': outcome,
            'requests': self.requests,
            'trace_id': self._trace_id,
            'span_id': self._span_id,
            'parent_id': None if self._parent is None else self._parent._span_id,  # noqa: SLF001
        }
        if exc_type is not None:
            event['error_type'] = exc_type.__name__
        LOGGER.info(self.operation, extra={'timing': event})


def count_request() -> None:
    """Count one attempted HTTP call in every enclosing operation."""
    current = _CURRENT.get()
    while current is not None:
        current.requests += 1
        current = current._parent  # noqa: SLF001


def annotate(**fields: TimingValue) -> None:
    """Attach safe scalar context to the currently measured operation."""
    if (current := _CURRENT.get()) is not None:
        current.fields.update(fields)


def observe_map_decode(input_size: int) -> Measurement:
    """Measure map decoding separately from file reads and layout construction."""
    return Measurement('map.decode', min_ms=50, input_size=input_size)


def timed[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Measure a synchronous operation without inspecting its arguments or result."""
    operation = f'{function.__module__}.{function.__qualname__}'

    @wraps(function)
    def measured(*args: P.args, **kwargs: P.kwargs) -> R:
        with Measurement(operation):
            return function(*args, **kwargs)

    return measured


def timed_detail[**P, R](function: Callable[P, R]) -> Callable[P, R]:
    """Record fine-grained work only when it takes 50 ms or fails."""
    operation = f'{function.__module__}.{function.__qualname__}'

    @wraps(function)
    def measured(*args: P.args, **kwargs: P.kwargs) -> R:
        with Measurement(operation, min_ms=50):
            return function(*args, **kwargs)

    return measured


def timed_async[**P, R](
    function: Callable[P, Awaitable[R]],
) -> Callable[P, Coroutine[None, None, R]]:
    """Measure one awaited operation, preserving its signature and cancellation."""
    operation = f'{function.__module__}.{function.__qualname__}'

    @wraps(function)
    async def measured(*args: P.args, **kwargs: P.kwargs) -> R:
        with Measurement(operation):
            return await function(*args, **kwargs)

    return measured
