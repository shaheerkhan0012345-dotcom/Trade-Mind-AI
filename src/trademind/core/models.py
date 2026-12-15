"""Shared domain models passed across TradeMind AI's three layers."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class AssetClass(StrEnum):
    EQUITY = "equity"
    CRYPTO = "crypto"
    FOREX = "forex"
    COMMODITY = "commodity"
    INDEX = "index"


class Timeframe(StrEnum):
    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"
    W1 = "1w"


class MarketRegime(StrEnum):
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"
    LOW_VOLATILITY = "low_volatility"
    UNKNOWN = "unknown"


class SignalDirection(StrEnum):
    LONG = "long"
    SHORT = "short"
    NEUTRAL = "neutral"


class OrderSide(StrEnum):
    BUY = "buy"
    SELL = "sell"


class OrderType(StrEnum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class OrderStatus(StrEnum):
    CREATED = "created"
    PENDING = "pending"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"
    UNKNOWN = "unknown"


class EventImpact(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class OHLCVBar(BaseModel):
    """Normalized OHLCV candlestick bar."""

    symbol: str
    timeframe: Timeframe
    timestamp: datetime
    open: float = Field(gt=0.0)
    high: float = Field(gt=0.0)
    low: float = Field(gt=0.0)
    close: float = Field(gt=0.0)
    volume: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _validate_high_low(self) -> OHLCVBar:
        if self.high < self.low:
            raise ValueError("high must be >= low")
        return self


class NewsItem(BaseModel):
    """Normalized financial news article or headline."""

    id: str
    title: str
    source: str
    published_at: datetime
    url: str | None = None
    symbols: list[str] = Field(default_factory=list)
    sentiment_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    summary: str | None = None


class EconomicEvent(BaseModel):
    """Scheduled macroeconomic event."""

    id: str
    title: str
    country: str
    currency: str
    scheduled_at: datetime
    impact: EventImpact
    actual: str | None = None
    forecast: str | None = None
    previous: str | None = None


class IndicatorResult(BaseModel):
    """Output of a technical indicator calculation."""

    name: str
    symbol: str
    timeframe: Timeframe
    timestamp: datetime
    values: dict[str, float] = Field(default_factory=dict)


class MarketAnalysis(BaseModel):
    """Synthesized market analysis produced by Layer 2."""

    symbol: str
    timeframe: Timeframe
    analyzed_at: datetime
    regime: MarketRegime
    trend_bias: SignalDirection
    key_support_levels: list[float] = Field(default_factory=list)
    key_resistance_levels: list[float] = Field(default_factory=list)
    volatility_note: str | None = None
    macro_risk_note: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class TradeSignal(BaseModel):
    """Risk-governed trade signal emitted by Layer 2 for Layer 3."""

    signal_id: str
    symbol: str
    direction: SignalDirection
    timeframe: Timeframe
    strategy_name: str
    entry_price: float = Field(gt=0.0)
    stop_loss: float = Field(gt=0.0)
    take_profit: float = Field(gt=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    risk_reward_ratio: float = Field(gt=0.0)
    generated_at: datetime
    invalidation_reason: str
    rationale: str = ""

    @model_validator(mode="after")
    def _validate_levels(self) -> TradeSignal:
        if self.direction == SignalDirection.LONG:
            if self.stop_loss >= self.entry_price:
                raise ValueError("LONG signal stop_loss must be below entry_price")
            if self.take_profit <= self.entry_price:
                raise ValueError("LONG signal take_profit must be above entry_price")
        elif self.direction == SignalDirection.SHORT:
            if self.stop_loss <= self.entry_price:
                raise ValueError("SHORT signal stop_loss must be above entry_price")
            if self.take_profit >= self.entry_price:
                raise ValueError("SHORT signal take_profit must be below entry_price")
        return self


class OrderRequest(BaseModel):
    """Order submission request sent to Layer 3 execution."""

    client_order_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType = OrderType.MARKET
    quantity: float = Field(gt=0.0)
    limit_price: float | None = Field(default=None, gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    signal_id: str | None = None


class OrderResult(BaseModel):
    """Execution outcome returned by Layer 3."""

    order_id: str
    client_order_id: str
    symbol: str
    status: OrderStatus
    filled_quantity: float = Field(ge=0.0)
    average_fill_price: float | None = Field(default=None, gt=0.0)
    timestamp: datetime
    message: str | None = None


class Position(BaseModel):
    """Active open position tracked by Layer 3 monitoring."""

    symbol: str
    side: OrderSide
    quantity: float = Field(gt=0.0)
    entry_price: float = Field(gt=0.0)
    current_price: float | None = Field(default=None, gt=0.0)
    stop_loss: float | None = Field(default=None, gt=0.0)
    take_profit: float | None = Field(default=None, gt=0.0)
    unrealized_pnl: float = 0.0
    opened_at: datetime
