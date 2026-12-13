"""Unit tests for TradeMind AI exception hierarchy."""

from __future__ import annotations

import pytest

from trademind.core.exceptions import (
    ConfigurationError,
    ExecutionError,
    IntelligenceError,
    KnowledgeSkillError,
    LiveExecutionUnauthorizedError,
    MarketDataError,
    RiskLimitExceededError,
    TradeMindError,
)


@pytest.mark.unit
def test_exception_inheritance() -> None:
    assert issubclass(ConfigurationError, TradeMindError)
    assert issubclass(KnowledgeSkillError, TradeMindError)
    assert issubclass(MarketDataError, IntelligenceError)
    assert issubclass(IntelligenceError, TradeMindError)
    assert issubclass(LiveExecutionUnauthorizedError, ExecutionError)
    assert issubclass(RiskLimitExceededError, ExecutionError)
    assert issubclass(ExecutionError, TradeMindError)


@pytest.mark.unit
def test_exception_context_formatting() -> None:
    err = MarketDataError("Request timed out", context={"provider": "polygon", "symbol": "AAPL"})
    rendered = str(err)
    assert "Request timed out" in rendered
    assert "provider='polygon'" in rendered
    assert "symbol='AAPL'" in rendered
