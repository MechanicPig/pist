"""Configure bounded JSON-lines timing logs without writing to the TUI console."""

import json
import logging
import warnings
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from platform import python_version
from typing import cast

from pist.timing import LOGGER, Measurement, TimingValue

from .paths import PIST_DIR

LOG_PATH = PIST_DIR / 'logs' / 'pist.log'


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


def configure_logging(path: Path = LOG_PATH) -> Path | None:
    """Install one application-owned sink; repeated setup does not duplicate logs."""
    for handler in LOGGER.handlers:
        if (
            isinstance(handler, RotatingFileHandler)
            and Path(handler.baseFilename) == path.resolve()
        ):
            return path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding='utf-8'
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
    return path
