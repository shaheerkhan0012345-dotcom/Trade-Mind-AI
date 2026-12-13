"""Unit tests for domain models and cross-layer Protocol interfaces."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from trademind.core.interfaces import (
    BrokerAdapter,
    ExecutionEngine,
    KnowledgeRepository,
    MarketDataProvider,
    SignalGenerator,
)
from trademind.core.models import (
    OHLCVBar,
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    Position,
    SignalDirection,
    Timeframe,
    TradeSignal,
)


@pytest.mark.unit
def test_ohlcv_bar_validates_high_low() -> None:
    with pytest.raises(ValueError, match="high must be >= low"):
        OHLCVBar(
            symbol="AAPL",
            timeframe=Timeframe.H1,
            timestamp=datetime.now(tz=UTC),
            open=100.0,
            high=95.0,
            low=98.0,
            close=99.0,
            volume=1000.0,
        )


@pytest.mark.unit
def test_trade_signal_validates_long_and_short_levels() -> None:
    now = datetime.now(tz=UTC)
    long_signal = TradeSignal(
        signal_id="sig-1",
        symbol="BTC/USD",
        direction=SignalDirection.LONG,
        timeframe=Timeframe.H4,
        strategy_name="trend_pullback",
        entry_price=50000.0,
        stop_loss=49000.0,
        take_profit=52000.0,
        confidence=0.75,
        risk_reward_ratio=2.0,
        generated_at=now,
        invalidation_reason="4H close below 49000",
    )
    assert long_signal.direction == SignalDirection.LONG

    with pytest.raises(ValueError, match="LONG signal stop_loss"):
        TradeSignal(
            signal_id="sig-2",
            symbol="BTC/USD",
            direction=SignalDirection.LONG,
            timeframe=Timeframe.H4,
            strategy_name="trend_pullback",
            entry_price=50000.0,
            stop_loss=51000.0,
            take_profit=52000.0,
            confidence=0.75,
            risk_reward_ratio=2.0,
            generated_at=now,
            invalidation_reason="invalid",
        )


@pytest.mark.unit
def test_protocol_runtime_checkable() -> None:
    class DummyMarketData:
        def fetch_ohlcv(
            self, symbol: str, timeframe: Timeframe, limit: int = 100
        ) -> list[OHLCVBar]:
            return []

    class DummyBroker:
        def submit_order(self, order: OrderRequest) -> OrderResult:
            return OrderResult(
                order_id="1",
                client_order_id=order.client_order_id,
                symbol=order.symbol,
                status=OrderStatus.FILLED,
                filled_quantity=order.quantity,
                timestamp=datetime.now(tz=UTC),
            )

        def cancel_order(self, order_id: str) -> OrderResult:
            raise NotImplementedError

        def get_positions(self) -> list[Position]:
            return []

    assert isinstance(DummyMarketData(), MarketDataProvider)
    assert isinstance(DummyBroker(), BrokerAdapter)
    assert not isinstance(DummyBroker(), ExecutionEngine)
    assert not isinstance(DummyMarketData(), KnowledgeRepository)
    assert not isinstance(DummyMarketData(), SignalGenerator)
    assert OrderSide.BUY == "buy"
