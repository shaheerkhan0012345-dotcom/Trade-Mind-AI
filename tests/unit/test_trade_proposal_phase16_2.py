"""Phase 16.2 tests for multi-market trade proposal validation and conversational rendering."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.exceptions import OrderValidationError
from trademind.core.models import AssetClass, Timeframe
from trademind.execution.proposal_presenter import (
    TradeProposalBuilder,
    render_trade_proposal,
)
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _sig(
    *,
    signal_id: str = "SIG-P1",
    symbol: str = "BTCUSDT",
    market: AssetClass = AssetClass.CRYPTO,
    direction: TradeDecision = TradeDecision.LONG,
    entry: float = 95000.0,
    stop: float = 94000.0,
    tp1: float = 97000.0,
    now: datetime | None = None,
) -> StructuredTradeSignal:
    ref = now or datetime.now(tz=UTC)
    return StructuredTradeSignal(
        signal_id=signal_id,
        asset=symbol,
        exchange_or_provider="mock",
        market_type=market,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=ref,
        entry_price=entry if direction != TradeDecision.NO_TRADE else None,
        stop_loss=stop if direction != TradeDecision.NO_TRADE else None,
        take_profit_1=tp1 if direction != TradeDecision.NO_TRADE else None,
        risk_reward=2.0 if direction != TradeDecision.NO_TRADE else None,
        position_size=0.1 if direction != TradeDecision.NO_TRADE else 0.0,
        risk_amount=100.0 if direction != TradeDecision.NO_TRADE else 0.0,
        supporting_technical_evidence=["EMA(20) > EMA(50)", "ADX(14) = 26.0"],
        invalidation_conditions=["Close below swing low"],
        market_conditions="trending_up",
        signal_expiry=ref + timedelta(hours=6),
        confidence_assessment=ConfidenceAssessment(score=0.75, tier=ConfidenceTier.MODERATE),
        strategy_name="trend_following",
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("symbol", "market", "entry", "stop", "tp1", "expected_unit"),
    [
        ("BTCUSDT", AssetClass.CRYPTO, 95000.0, 94000.0, 97000.0, "units"),
        ("EUR/USD", AssetClass.FOREX, 1.1000, 1.0950, 1.1100, "lots"),
        ("AAPL", AssetClass.EQUITY, 200.0, 195.0, 210.0, "shares"),
        ("SPY", AssetClass.INDEX, 580.0, 575.0, 590.0, "shares"),
        ("CL", AssetClass.COMMODITY, 70.0, 69.5, 71.0, "contracts"),
    ],
)
def test_proposal_creation_and_rendering_all_5_markets(
    symbol: str,
    market: AssetClass,
    entry: float,
    stop: float,
    tp1: float,
    expected_unit: str,
) -> None:
    now = datetime.now(tz=UTC)
    builder = TradeProposalBuilder()
    prop = builder.build(
        _sig(symbol=symbol, market=market, entry=entry, stop=stop, tp1=tp1, now=now),
        reference_price=entry,
        current_price=entry,
        account_balance=100_000.0,
        available_balance=100_000.0,
        economic_events=["US CPI in 4h"],
        now=now,
    )
    assert prop.identification.market_category == market.value
    assert prop.trade_parameters.units == expected_unit
    assert prop.trade_parameters.quantity > 0
    assert prop.status == "PENDING REVIEW"
    assert prop.risk.estimated_max_loss > 0
    assert prop.risk.estimated_fees >= 0

    rendered = render_trade_proposal(prop)
    assert "TRADE PROPOSAL" in rendered
    assert symbol in rendered
    assert "Status: PENDING REVIEW" in rendered
    assert "AWAITING REVIEW" in rendered


@pytest.mark.unit
def test_proposal_validation_failures() -> None:
    now = datetime.now(tz=UTC)
    builder = TradeProposalBuilder()

    # 1. Invalid LONG levels
    with pytest.raises(OrderValidationError, match="Invalid LONG"):
        builder.build(
            _sig(entry=100.0, stop=105.0, tp1=110.0, now=now),
            reference_price=100.0,
            account_balance=100_000.0,
            available_balance=100_000.0,
            now=now,
        )

    # 2. Unavailable account data
    with pytest.raises(OrderValidationError, match="unavailable account data"):
        builder.build(
            _sig(now=now),
            reference_price=95000.0,
            account_balance=None,
            available_balance=100_000.0,
            now=now,
        )

    # 3. Unsupported contracts (cash index SPX, unknown commodity)
    with pytest.raises(OrderValidationError, match="non-tradable"):
        builder.build(
            _sig(
                symbol="SPX",
                market=AssetClass.INDEX,
                entry=5800.0,
                stop=5780.0,
                tp1=5840.0,
                now=now,
            ),
            reference_price=5800.0,
            account_balance=100_000.0,
            available_balance=100_000.0,
            now=now,
        )
    with pytest.raises(OrderValidationError, match="Unsupported commodity"):
        builder.build(
            _sig(
                symbol="XYZ_COMM",
                market=AssetClass.COMMODITY,
                entry=50.0,
                stop=48.0,
                tp1=54.0,
                now=now,
            ),
            reference_price=50.0,
            account_balance=100_000.0,
            available_balance=100_000.0,
            now=now,
        )

    # 4. Precision / minimum order size error (tiny equity account -> < 1 whole share)
    with pytest.raises(OrderValidationError, match="below minimum order size"):
        builder.build(
            _sig(
                symbol="AAPL", market=AssetClass.EQUITY, entry=500.0, stop=480.0, tp1=540.0, now=now
            ),
            reference_price=500.0,
            account_balance=1000.0,
            available_balance=1000.0,
            now=now,
        )

    # 5. Missing fees / slippage
    with pytest.raises(OrderValidationError, match="Fee and slippage"):
        builder.build(
            _sig(now=now),
            reference_price=95000.0,
            account_balance=100_000.0,
            available_balance=100_000.0,
            fee_bps_per_side=None,
            now=now,
        )

    # 6. Insufficient available balance
    with pytest.raises(OrderValidationError, match="Insufficient available balance"):
        builder.build(
            _sig(
                symbol="AAPL", market=AssetClass.EQUITY, entry=200.0, stop=199.0, tp1=202.0, now=now
            ),
            reference_price=200.0,
            account_balance=100_000.0,
            available_balance=10.0,
            now=now,
        )

    # 7. NO_TRADE blocked
    with pytest.raises(OrderValidationError, match="NO_TRADE"):
        builder.build(
            _sig(direction=TradeDecision.NO_TRADE, now=now),
            reference_price=95000.0,
            account_balance=100_000.0,
            available_balance=100_000.0,
            now=now,
        )
