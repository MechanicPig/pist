"""Operation timings preserve execution and correlate async/threaded work."""

import asyncio
import logging
from itertools import count
from typing import cast
lazy from collections.abc import Iterator

import pytest

from berries.game.levels import LevelSide
from berries.game.saves.files.collab_utils2 import CollabUtils2Save
from berries.game.saves.lazy_session import LazySession
from pist import timing
from pist.saves import SaveProgress
from test_support.save_docs import parsed_session


@pytest.fixture(autouse=True)
def restore_logger() -> Iterator[None]:
    logger = timing.LOGGER
    handlers, level, propagate = list(logger.handlers), logger.level, logger.propagate
    logger.handlers = []
    logger.propagate = True
    yield
    for handler in logger.handlers:
        handler.close()
    logger.handlers = handlers
    logger.setLevel(level)
    logger.propagate = propagate


def events(caplog: pytest.LogCaptureFixture) -> dict[str, dict[str, timing.TimingValue]]:
    return {
        record.getMessage(): cast(dict[str, timing.TimingValue], record.__dict__['timing'])
        for record in caplog.records
        if record.name == 'pist.timing'
    }


def test_disabled_timings_do_not_read_clock_or_inspect_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timing.LOGGER.setLevel(logging.WARNING)

    def forbidden() -> float:
        raise AssertionError('Disabled timing should not sample the clock.')

    monkeypatch.setattr(timing, 'perf_counter', forbidden)

    @timing.timed
    def identity(value: str) -> str:
        return value

    assert identity('secret') == 'secret'


def test_nested_duration_context_and_request_count(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = iter((1.0, 1.025, 1.075, 1.125))
    monkeypatch.setattr(timing, 'perf_counter', lambda: next(clock))
    with (
        caplog.at_level(logging.INFO, logger='pist.timing'),
        timing.Measurement('parent', local_id=12),
        timing.Measurement('child'),
    ):
        timing.annotate(rows=3)
        timing.count_request()
    observed = events(caplog)
    assert observed['parent']['elapsed_ms'] == 125
    assert observed['child']['elapsed_ms'] == 50
    assert observed['child']['parent_id'] == observed['parent']['span_id']
    assert observed['child']['trace_id'] == observed['parent']['trace_id']
    assert observed['child']['rows'] == 3
    assert observed['parent']['requests'] == observed['child']['requests'] == 1
    assert observed['parent']['local_id'] == 12


def test_errors_and_cancellation_propagate_without_logging_payloads(
    caplog: pytest.LogCaptureFixture,
) -> None:
    @timing.timed
    def fail(password: str) -> None:
        raise ValueError(password)

    @timing.timed_async
    async def cancel() -> None:
        raise asyncio.CancelledError

    with caplog.at_level(logging.INFO, logger='pist.timing'):
        with pytest.raises(ValueError, match='private-token'):
            fail('private-token')
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(cancel())
    values = list(events(caplog).values())
    assert [value['outcome'] for value in values] == ['error', 'cancelled']
    assert [value['error_type'] for value in values] == ['ValueError', 'CancelledError']
    assert 'private-token' not in caplog.text and 'private-token' not in str(values)
    assert fail.__name__ == 'fail' and cancel.__name__ == 'cancel'


def test_async_siblings_and_worker_threads_share_only_their_parent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def child(name: str) -> None:
        with timing.Measurement(name):
            timing.count_request()
            await asyncio.sleep(0)

    def threaded() -> None:
        with timing.Measurement('thread'):
            timing.count_request()

    async def run() -> None:
        with timing.Measurement('root'):
            await asyncio.gather(child('left'), child('right'), asyncio.to_thread(threaded))

    with caplog.at_level(logging.INFO, logger='pist.timing'):
        asyncio.run(run())
        with timing.Measurement('separate'):
            pass
    observed = events(caplog)
    assert observed['root']['requests'] == 3
    for name in ('left', 'right', 'thread'):
        assert observed[name]['parent_id'] == observed['root']['span_id']
        assert observed[name]['requests'] == 1
    assert observed['separate']['parent_id'] is None
    assert observed['separate']['trace_id'] != observed['root']['trace_id']


def test_collab_decode_timing_only_covers_reads_without_a_value(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    xml = parsed_session('Map', LevelSide.A).tostring()
    entry = LazySession('Map', xml)
    collab = CollabUtils2Save()
    collab.sessions.add(entry)
    collab.sessions.add(LazySession('Bad', '<broken'))
    save = SaveProgress(0, {}, collab=collab)
    # Every measured operation exceeds the threshold, including accidental cache-hit timings.
    monkeypatch.setattr(timing, 'perf_counter', count().__next__)
    operation = 'save.collab_session.decode'
    with caplog.at_level(logging.INFO, logger='pist.timing'):
        assert save.is_in_progress('Map', LevelSide.A)
        assert events(caplog)[operation]['xml_length'] == len(xml)
        caplog.clear()
        assert save.is_in_progress('Map', LevelSide.A)
        entry.value = parsed_session('Map', LevelSide.B)
        assert save.is_in_progress('Map', LevelSide.B)
        assert operation not in events(caplog)
        del entry.value
        assert save.is_in_progress('Map', LevelSide.A)
        assert events(caplog)[operation]['outcome'] == 'ok'
        with pytest.raises(ValueError, match='Bad'):
            save.is_in_progress('Bad', LevelSide.A)
        assert events(caplog)[operation]['outcome'] == 'error'


def test_detail_threshold_still_records_failures(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timing, 'perf_counter', lambda: 1.0)
    with caplog.at_level(logging.INFO, logger='pist.timing'):
        with timing.Measurement('fast', min_ms=50):
            pass
        with pytest.raises(ValueError), timing.Measurement('bad', min_ms=50):
            raise ValueError('bad input')
        with timing.Measurement('failed', min_ms=50) as measurement:
            measurement.outcome = 'failed'
    assert set(events(caplog)) == {'bad', 'failed'}
