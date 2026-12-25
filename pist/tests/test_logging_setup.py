"""Default timing files are bounded JSONL and never duplicate handlers."""

import json
import os
import subprocess
import sys
from logging.handlers import RotatingFileHandler
lazy from collections.abc import Iterator
lazy from pathlib import Path

import pytest

from pist.logging_setup import configure_logging
from pist.timing import LOGGER, Measurement


@pytest.fixture(autouse=True)
def restore_logger() -> Iterator[None]:
    handlers, level, propagate = list(LOGGER.handlers), LOGGER.level, LOGGER.propagate
    LOGGER.handlers = []
    yield
    for handler in LOGGER.handlers:
        handler.close()
    LOGGER.handlers = handlers
    LOGGER.setLevel(level)
    LOGGER.propagate = propagate


def test_timing_file_has_context_and_no_exception_payload(tmp_path: Path) -> None:
    path = tmp_path / 'logs' / 'pist.log'
    assert configure_logging(path) == path
    assert configure_logging(path) == path
    with Measurement('records.sync', local_id=42) as measurement:
        measurement.outcome = 'failed'
    with pytest.raises(ValueError), Measurement('network.request'):
        raise ValueError('private access-token and response contents')
    values = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    assert [value['operation'] for value in values] == [
        'pist.logging.ready',
        'records.sync',
        'network.request',
    ]
    assert values[1]['local_id'] == 42 and values[1]['outcome'] == 'failed'
    assert values[2]['error_type'] == 'ValueError'
    assert 'access-token' not in path.read_text(encoding='utf-8')
    assert all(value['timestamp'].endswith('+00:00') and value['pid'] > 0 for value in values)
    assert not LOGGER.propagate


def test_rotation_keeps_only_three_backups(tmp_path: Path) -> None:
    path = tmp_path / 'pist.log'
    configure_logging(path)
    handler = LOGGER.handlers[0]
    assert isinstance(handler, RotatingFileHandler)
    assert handler.maxBytes == 5 * 1024 * 1024 and handler.backupCount == 3
    handler.maxBytes = 300
    for i in range(10):
        with Measurement('sample', sample=i):
            pass
    assert {file.name for file in tmp_path.iterdir()} == {
        'pist.log',
        'pist.log.1',
        'pist.log.2',
        'pist.log.3',
    }


def test_unwritable_log_destination_does_not_block_work(tmp_path: Path) -> None:
    blocked = tmp_path / 'file'
    blocked.write_text('occupied', encoding='utf-8')
    with pytest.warns(RuntimeWarning, match='无法创建性能日志'):
        assert configure_logging(blocked / 'pist.log') is None
    assert not LOGGER.handlers


def test_processes_rotate_separate_logs(tmp_path: Path) -> None:
    script = """
from pist.logging_setup import configure_logging
from pist.timing import LOGGER, Measurement

configure_logging()
LOGGER.handlers[0].maxBytes = 300
for _ in range(10):
    with Measurement('sample'):
        pass
"""
    command = [sys.executable, '-c', script]
    env = {**os.environ, 'PIST_DATA_DIR': str(tmp_path)}
    with subprocess.Popen(command, env=env) as first, subprocess.Popen(command, env=env) as second:
        assert first.wait(timeout=15) == second.wait(timeout=15) == 0

    bases = list((tmp_path / 'logs').glob('pist-*.log'))
    assert len(bases) == 2
    pids: set[int] = set()
    for base in bases:
        pid = int(base.name.split('-')[1])
        pids.add(pid)
        files = list(base.parent.glob(f'{base.name}*'))
        assert len(files) == 4
        for file in files:
            entries = [json.loads(line) for line in file.read_text(encoding='utf-8').splitlines()]
            assert {entry['pid'] for entry in entries} == {pid}
    assert len(pids) == 2
