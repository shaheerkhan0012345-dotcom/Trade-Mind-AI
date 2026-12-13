"""Shared pytest fixtures for TradeMind AI."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from trademind.core.config import reset_settings_cache


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Iterator[None]:
    """Ensure each test starts with a clean settings cache."""
    reset_settings_cache()
    yield
    reset_settings_cache()


@pytest.fixture
def repo_root() -> Path:
    """Return the repository root path."""
    return Path(__file__).resolve().parent.parent
