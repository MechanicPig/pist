"""Configure bounded JSON-lines timing logs without writing to the TUI console."""

import json
import logging
import os
import re
import warnings
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from platform import python_version
from time import time_ns
from typing import cast

from pist.timing import LOGGER, Measurement, TimingValue

from .paths import PIST_DIR

_LOG_DIR = PIST_DIR / 'logs'
_PROCESS_LOG = re.compile(r'pist-(?P<pid>[0-9]+)-[0-9]+\.log')
_PROCESS_START = time_ns()
_RETAIN_LOGS = 8
_BACKUP_COUNT = 3


class TimingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = cast(dict[str, TimingValue], record.__dict__.get('timing', {}))
        return json.dumps(
            {
                **fields,
                'timestamp': datetime.fromtimestamp(record.created, UTC).isoformat(
                    timespec='milliseconds'
                ),
                'pid': record.process,
                'operation': record.getMessage(),
            },
            ensure_ascii=False,
            allow_nan=False,
        )


def _prune_logs(path: Path) -> None:
    """Keep recent process logs and leave files still owned by live processes."""
    logs = sorted(
        (file for file in path.parent.glob('pist-*-*.log') if _PROCESS_LOG.fullmatch(file.name)),
        key=lambda file: file.stat().st_mtime_ns,
        reverse=True,
    )
    for old in logs[_RETAIN_LOGS:]:
        if old == path:
            continue
        if os.name != 'nt':
            match = _PROCESS_LOG.fullmatch(old.name)
            assert match is not None
            try:
                os.kill(int(match['pid']), 0)
            except ProcessLookupError:
                pass
            except PermissionError:
                continue
            else:
                continue
        # On Windows an open FileHandler prevents deletion of the base file.
        try:
            old.unlink(missing_ok=True)
        except PermissionError:
            continue
        for i in range(1, _BACKUP_COUNT + 1):
            old.with_suffix(f'.log.{i}').unlink(missing_ok=True)


def configure_logging(path: Path | None = None) -> Path | None:
    """Install one application-owned sink; repeated setup does not duplicate logs."""
    process_log = path is None
    if path is None:
        path = _LOG_DIR / f'pist-{os.getpid()}-{_PROCESS_START}.log'
    for handler in LOGGER.handlers:
        if (
            isinstance(handler, RotatingFileHandler)
            and Path(handler.baseFilename) == path.resolve()
        ):
            return path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=5 * 1024 * 1024, backupCount=_BACKUP_COUNT, encoding='utf-8'
        )
    except OSError as error:
        warnings.warn(
            f'无法创建性能日志 {path}（{type(error).__name__}）。', RuntimeWarning, stacklevel=2
        )
        return None
    handler.setFormatter(TimingFormatter())
    LOGGER.addHandler(handler)
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    with Measurement('pist.logging.ready', python=python_version()):
        pass
    if process_log:
        try:
            _prune_logs(path)
        except OSError:
            # Concurrent rotation or cleanup may remove an entry we just listed.
            pass
    return path
