"""Secure, typed configuration management for TradeMind AI."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from trademind.core.exceptions import ConfigurationError


class LoggingSettings(BaseModel):
    """Logging configuration."""

    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    format: Literal["text", "json"] = "text"
    redact_secrets: bool = True
    file_path: str | None = None
    max_bytes: int = Field(default=5_000_000, ge=1024)
    backup_count: int = Field(default=5, ge=1, le=50)


class MarketDataSettings(BaseModel):
    """Layer 2 market data provider configuration."""

    provider: str = "none"
    api_key: SecretStr | None = None
    api_secret: SecretStr | None = None
    base_url: str | None = None
    timeout_seconds: int = Field(default=15, ge=1, le=120)


class NewsSettings(BaseModel):
    """Layer 2 financial news provider configuration."""

    provider: str = "none"
    api_key: SecretStr | None = None
    timeout_seconds: int = Field(default=15, ge=1, le=120)


class CalendarSettings(BaseModel):
    """Layer 2 economic calendar provider configuration."""

    provider: str = "none"
    api_key: SecretStr | None = None
    timeout_seconds: int = Field(default=15, ge=1, le=120)


class RiskSettings(BaseModel):
    """Risk-management guardrails enforced across Layer 2 and Layer 3."""

    max_risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=10.0)
    max_daily_loss_pct: float = Field(default=3.0, gt=0.0, le=25.0)
    max_open_positions: int = Field(default=5, ge=1, le=100)
    min_risk_reward_ratio: float = Field(default=1.5, ge=1.0, le=20.0)
    require_stop_loss: bool = True


class ExecutionSettings(BaseModel):
    """Layer 3 execution configuration with safe defaults."""

    mode: Literal["paper", "live"] = "paper"
    live_trading_enabled: bool = False
    broker: str = "paper_sim"
    broker_api_key: SecretStr | None = None
    broker_api_secret: SecretStr | None = None
    broker_base_url: str | None = None
    sandbox_enabled: bool = False
    sandbox_broker: str = "alpaca_paper"
    sandbox_api_key: SecretStr | None = None
    sandbox_api_secret: SecretStr | None = None
    sandbox_base_url: str | None = None
    initial_paper_balance: float = Field(default=100_000.0, gt=0.0)
    simulated_fee_bps: float = Field(default=5.0, ge=0.0, le=100.0)
    simulated_slippage_bps: float = Field(default=3.0, ge=0.0, le=100.0)
    default_currency: str = Field(default="USD", min_length=3, max_length=10)

    @model_validator(mode="after")
    def _validate_live_authorization(self) -> ExecutionSettings:
        if self.mode == "live" and not self.live_trading_enabled:
            raise ConfigurationError(
                "Live execution mode requires live_trading_enabled=True.",
                context={"mode": self.mode, "live_trading_enabled": self.live_trading_enabled},
            )
        return self


class MonitoringSettings(BaseModel):
    """Controlled paper-trading monitor & data freshness settings."""

    enabled: bool = False
    paper_execution_enabled: bool = False
    poll_interval_seconds: int = Field(default=60, ge=5, le=86_400)
    max_candle_age_seconds: int = Field(default=7_200, ge=60, le=604_800)
    state_dir: str = "data"


class Settings(BaseSettings):
    """Root application settings loaded from environment and .env files."""

    environment: Literal["development", "staging", "production", "test"] = "development"
    debug: bool = False

    log: LoggingSettings = Field(default_factory=LoggingSettings)
    market_data: MarketDataSettings = Field(default_factory=MarketDataSettings)
    news: NewsSettings = Field(default_factory=NewsSettings)
    calendar: CalendarSettings = Field(default_factory=CalendarSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    execution: ExecutionSettings = Field(default_factory=ExecutionSettings)
    monitoring: MonitoringSettings = Field(default_factory=MonitoringSettings)

    model_config = SettingsConfigDict(
        env_prefix="TRADEMIND_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def collected_secrets(self) -> list[str]:
        """Return raw secret values (non-empty) for log redaction."""
        candidates = [
            self.market_data.api_key,
            self.market_data.api_secret,
            self.news.api_key,
            self.calendar.api_key,
            self.execution.broker_api_key,
            self.execution.broker_api_secret,
            self.execution.sandbox_api_key,
            self.execution.sandbox_api_secret,
        ]
        secrets: list[str] = []
        for item in candidates:
            if item is not None:
                val = item.get_secret_value()
                if val:
                    secrets.append(val)
        return secrets


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear the cached settings instance (useful in tests)."""
    get_settings.cache_clear()
