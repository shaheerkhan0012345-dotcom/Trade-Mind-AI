"""Structured exception hierarchy for TradeMind AI."""

from __future__ import annotations

from typing import Any

from trademind.core.security import redact_secrets, redact_value


class TradeMindError(Exception):
    """Base exception for all TradeMind AI errors."""

    def __init__(self, message: str, *, context: dict[str, Any] | None = None) -> None:
        safe_msg = redact_secrets(message)
        self.message = safe_msg
        self.context: dict[str, Any] = redact_value(context) if context else {}
        super().__init__(safe_msg)

    def __str__(self) -> str:
        if not self.context:
            return self.message
        ctx_str = ", ".join(f"{k}={v!r}" for k, v in self.context.items())
        return f"{self.message} ({ctx_str})"


class ConfigurationError(TradeMindError):
    """Raised when configuration or environment settings are invalid or missing."""


# --- Layer 1: Knowledge Skill Exceptions --------------------------------------


class KnowledgeSkillError(TradeMindError):
    """Base exception for Layer 1 knowledge and rule loading errors."""


# --- Layer 2: Intelligence Engine Exceptions ----------------------------------


class IntelligenceError(TradeMindError):
    """Base exception for Layer 2 intelligence engine failures."""


class MarketDataError(IntelligenceError):
    """Raised when market data retrieval or normalization fails."""


class NewsIntegrationError(IntelligenceError):
    """Raised when financial news retrieval or parsing fails."""


class CalendarIntegrationError(IntelligenceError):
    """Raised when economic calendar retrieval or parsing fails."""


class IndicatorCalculationError(IntelligenceError):
    """Raised when technical indicator calculation fails or receives invalid input."""


class AnalysisError(IntelligenceError):
    """Raised when market analysis cannot be completed."""


class StrategySelectionError(IntelligenceError):
    """Raised when strategy selection fails or no strategy is applicable."""


class SignalGenerationError(IntelligenceError):
    """Raised when trade signal generation or validation fails."""


# --- Layer 3: Execution Layer Exceptions --------------------------------------


class ExecutionError(TradeMindError):
    """Base exception for Layer 3 execution layer failures."""


class PaperTradingError(ExecutionError):
    """Raised when paper trading simulation encounters an invalid state or order."""


class BrokerAdapterError(ExecutionError):
    """Raised when an external broker or exchange adapter fails."""


class LiveExecutionUnauthorizedError(ExecutionError):
    """Raised when live execution is attempted without explicit authorization."""


class RiskLimitExceededError(ExecutionError):
    """Raised when an order or signal violates configured risk guardrails."""


class OrderValidationError(ExecutionError):
    """Raised when an order request fails pre-trade validation."""
