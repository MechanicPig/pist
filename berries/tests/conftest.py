"""Shared Berries test fixtures."""

lazy from pathlib import Path

import pytest


@pytest.fixture
def isolated_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep both CLI defaults and writes separate from the user's installation."""
    directory = tmp_path / 'cli-data'
    monkeypatch.setenv('BERRIES_DATA_DIR', str(directory))
    (tmp_path / '.git').mkdir()
    monkeypatch.chdir(tmp_path)
    return directory
