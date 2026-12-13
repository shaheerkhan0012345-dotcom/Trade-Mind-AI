"""Unit tests for configuration management."""

from __future__ import annotations

import pytest

from trademind.core.config import ExecutionSettings, Settings, get_settings
from trademind.core.exceptions import ConfigurationError


@pytest.mark.unit
def test_default_settings_are_safe() -> None:
    settings = Settings(_env_file=None)
    assert settings.environment == "development"
    assert settings.execution.mode == "paper"
    assert settings.execution.live_trading_enabled is False
    assert settings.risk.require_stop_loss is True
    assert settings.log.redact_secrets is True


@pytest.mark.unit
def test_live_mode_requires_explicit_authorization() -> None:
    with pytest.raises(ConfigurationError, match="live_trading_enabled=True"):
        ExecutionSettings(mode="live", live_trading_enabled=False)


@pytest.mark.unit
def test_live_mode_allowed_when_explicitly_enabled() -> None:
    cfg = ExecutionSettings(mode="live", live_trading_enabled=True)
    assert cfg.mode == "live"
    assert cfg.live_trading_enabled is True


@pytest.mark.unit
def test_env_overrides_and_secret_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRADEMIND_ENVIRONMENT", "test")
    monkeypatch.setenv("TRADEMIND_MARKET_DATA__PROVIDER", "polygon")
    monkeypatch.setenv("TRADEMIND_MARKET_DATA__API_KEY", "super-secret-key-123")
    monkeypatch.setenv("TRADEMIND_RISK__MAX_OPEN_POSITIONS", "3")

    settings = get_settings()
    assert settings.environment == "test"
    assert settings.market_data.provider == "polygon"
    assert settings.risk.max_open_positions == 3
    assert "super-secret-key-123" in settings.collected_secrets()
    # SecretStr should not leak raw secret in repr
    assert "super-secret-key-123" not in repr(settings.market_data)
