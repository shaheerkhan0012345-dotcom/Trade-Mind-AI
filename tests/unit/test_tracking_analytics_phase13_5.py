"""Deterministic isolated tests for Phase 13.5 Signal Tracking & Performance Analytics."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import PaperTradingError
from trademind.core.models import (
    AssetClass,
    MarketRegime,
    OHLCVBar,
    OrderSide,
    OrderStatus,
    OrderType,
    Timeframe,
)
from trademind.execution.paper.engine import PaperOrderRecord, PaperTradeRecord
from trademind.execution.tracking import (
    PerformanceAnalyticsEngine,
    ResultCategory,
    SignalLifecycleStatus,
    SignalOutcome,
    SignalTracker,
)
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle


def _make_signal(
    sid: str,
    *,
    now: datetime,
    direction: TradeDecision = TradeDecision.LONG,
    entry: float | None = 100.0,
    sl: float | None = 95.0,
    tp: float | None = 110.0,
    strategy: str = "trend_following",
    confidence: float = 0.8,
) -> StructuredTradeSignal:
    return StructuredTradeSignal(
        signal_id=sid,
        asset="BTCUSDT",
        exchange_or_provider="binance",
        market_type=AssetClass.CRYPTO,
        direction=direction,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        entry_price=entry,
        stop_loss=sl,
        take_profit_1=tp,
        risk_reward=2.0 if direction != TradeDecision.NO_TRADE else None,
        position_size=1.0 if direction != TradeDecision.NO_TRADE else 0.0,
        risk_amount=5.0 if direction != TradeDecision.NO_TRADE else 0.0,
        market_conditions="trending_up",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(
            score=confidence,
            tier=ConfidenceTier.HIGH if confidence >= 0.78 else ConfidenceTier.MODERATE,
        ),
        strategy_name=strategy,
    )


@pytest.mark.unit
def test_signal_lifecycle_transitions_expiration_and_duplicate_resolution(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    tracker = SignalTracker()

    # NO_TRADE -> REJECTED lifecycle
    sig_no = _make_signal(
        "s-no",
        now=now,
        direction=TradeDecision.NO_TRADE,
        entry=None,
        sl=None,
        tp=None,
        confidence=0.0,
    )
    rec_no = tracker.record_signal(sig_no, market_regime=MarketRegime.RANGING)
    assert rec_no.lifecycle_status == SignalLifecycleStatus.REJECTED

    # Eligible signal -> expires when entry not reached before expires_at
    sig_exp = _make_signal("s-exp", now=now, entry=90.0, sl=85.0, tp=100.0)
    tracker.record_signal(sig_exp, market_regime=MarketRegime.TRENDING_UP)
    tracker.evaluate_candles(
        "BTCUSDT",
        [
            OHLCVBar(
                symbol="BTCUSDT",
                timeframe=Timeframe.H1,
                timestamp=now + timedelta(hours=5),
                open=95.0,
                high=98.0,
                low=94.0,
                close=97.0,
                volume=100.0,
            )
        ],
    )
    exp_rec = next(r for r in tracker.list_records() if r.signal_id == "s-exp")
    assert exp_rec.outcome == SignalOutcome.EXPIRED_UNFILLED
    assert exp_rec.lifecycle_status == SignalLifecycleStatus.EXPIRED

    # Cannot cancel an already terminal signal
    with pytest.raises(PaperTradingError, match="already-resolved"):
        tracker.cancel_signal("s-exp")

    # Cancel a pending signal
    sig_can = _make_signal("s-can", now=now)
    tracker.record_signal(sig_can)
    can_rec = tracker.cancel_signal("s-can", reason="user_cancelled")
    assert can_rec.lifecycle_status == SignalLifecycleStatus.CANCELLED

    # Save and reload with .bak recovery
    p = tmp_path / "tracker.json"
    tracker.save(p)
    tracker.save(p)
    p.write_text("{corrupt", encoding="utf-8")
    loaded = SignalTracker.load(p)
    assert len(loaded.list_records()) == 3


@pytest.mark.unit
def test_tp_sl_mfe_mae_and_ambiguous_ltf_resolution() -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    tracker = SignalTracker()

    # TP hit after partial drawdown (MAE & MFE tracked)
    sig_tp = _make_signal("s-tp", now=now, entry=100.0, sl=95.0, tp=110.0)
    tracker.record_signal(sig_tp, executed_as_paper_trade=True)
    bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now + timedelta(hours=1),
            open=101.0,
            high=104.0,
            low=97.0,  # touches entry=100, MAE=3, MFE=4
            close=103.0,
            volume=100.0,
        ),
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now + timedelta(hours=2),
            open=103.0,
            high=112.0,  # hits TP=110, MFE=12
            low=102.0,
            close=111.0,
            volume=100.0,
        ),
    ]
    tracker.evaluate_candles("BTCUSDT", bars)
    tp_rec = next(r for r in tracker.list_records() if r.signal_id == "s-tp")
    assert tp_rec.outcome == SignalOutcome.WIN_TP
    assert tp_rec.lifecycle_status == SignalLifecycleStatus.TAKE_PROFIT_REACHED
    assert tp_rec.mfe == pytest.approx(12.0)
    assert tp_rec.mae == pytest.approx(3.0)
    assert tp_rec.realized_r == pytest.approx(2.0)

    # Duplicate resolution call does not mutate resolved record
    assert tracker.evaluate_candles("BTCUSDT", bars) == []

    # Ambiguous candle without LTF -> conservative AMBIGUOUS_SL_TP (-1.0R)
    sig_amb = _make_signal("s-amb", now=now, entry=100.0, sl=95.0, tp=110.0)
    tracker.record_signal(sig_amb)
    amb_bar = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=now + timedelta(hours=1),
            open=100.0,
            high=112.0,
            low=93.0,
            close=105.0,
            volume=100.0,
        )
    ]
    tracker.evaluate_candles("BTCUSDT", amb_bar)
    amb_rec = next(r for r in tracker.list_records() if r.signal_id == "s-amb")
    assert amb_rec.outcome == SignalOutcome.AMBIGUOUS_SL_TP
    assert amb_rec.realized_r == -1.0

    # Same ambiguous 1h candle WITH 15m LTF bars showing TP hit first -> WIN_TP
    sig_ltf = _make_signal("s-ltf", now=now, entry=100.0, sl=95.0, tp=110.0)
    tracker.record_signal(sig_ltf)
    ltf_bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.M15,
            timestamp=now + timedelta(hours=1),
            open=100.0,
            high=111.0,
            low=99.0,
            close=109.0,
            volume=50.0,
        ),
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.M15,
            timestamp=now + timedelta(hours=1, minutes=15),
            open=109.0,
            high=109.0,
            low=93.0,
            close=94.0,
            volume=50.0,
        ),
    ]
    tracker.evaluate_candles("BTCUSDT", amb_bar, ltf_bars=ltf_bars)
    ltf_rec = next(r for r in tracker.list_records() if r.signal_id == "s-ltf")
    assert ltf_rec.outcome == SignalOutcome.WIN_TP
    assert ltf_rec.realized_r == pytest.approx(2.0)


@pytest.mark.unit
def test_performance_metrics_zero_trades_and_breakdowns() -> None:
    engine = PerformanceAnalyticsEngine()

    # Zero-trade report
    zero_rep = engine.analyze_paper_performance(signals=[], paper_trades=[])
    assert zero_rep.category == ResultCategory.FORWARD_PAPER_TRADING
    assert zero_rep.profit_factor is None
    assert "0 closed trades" in zero_rep.profit_factor_note
    assert zero_rep.sample_size_sufficient is False

    # Manual calculation verification: 2 wins (+200, +100), 1 loss (-100)
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    trades = [
        PaperTradeRecord(
            trade_id="t1",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            quantity=1.0,
            entry_price=100.0,
            exit_price=120.0,
            fees_paid=2.0,
            realized_pnl=200.0,
            status="closed",
            opened_at=now,
            closed_at=now + timedelta(hours=2),
        ),
        PaperTradeRecord(
            trade_id="t2",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            quantity=1.0,
            entry_price=100.0,
            exit_price=110.0,
            fees_paid=2.0,
            realized_pnl=100.0,
            status="closed",
            opened_at=now,
            closed_at=now + timedelta(hours=4),
        ),
        PaperTradeRecord(
            trade_id="t3",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            quantity=1.0,
            entry_price=100.0,
            exit_price=90.0,
            fees_paid=2.0,
            realized_pnl=-100.0,
            status="closed",
            opened_at=now,
            closed_at=now + timedelta(hours=1),
        ),
    ]
    orders = [
        PaperOrderRecord(
            order_id="o1",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            requested_quantity=1.0,
            executed_quantity=1.0,
            status=OrderStatus.FILLED,
            created_at=now,
            fees=2.0,
            slippage=1.5,
        )
    ]
    tracker = SignalTracker()
    s1 = _make_signal("s1", now=now, strategy="trend_following", confidence=0.82)
    r1 = tracker.record_signal(
        s1, market_regime=MarketRegime.TRENDING_UP, executed_as_paper_trade=True
    )
    tracker._records["s1"] = r1.model_copy(
        update={"outcome": SignalOutcome.WIN_TP, "realized_r": 2.0, "realized_pnl": 200.0}
    )

    rep = engine.analyze_paper_performance(
        signals=tracker.list_records(),
        paper_trades=trades,
        order_history=orders,
        initial_balance=10_000.0,
        max_drawdown_pct=1.0,
    )
    assert rep.closed_trades == 3
    assert rep.winning_trades == 2
    assert rep.losing_trades == 1
    assert rep.gross_profit == pytest.approx(300.0)
    assert rep.gross_loss == pytest.approx(100.0)
    assert rep.net_pnl == pytest.approx(200.0)
    assert rep.profit_factor == pytest.approx(3.0)
    assert rep.average_win == pytest.approx(150.0)
    assert rep.average_loss == pytest.approx(100.0)
    assert rep.expectancy == pytest.approx(66.67, abs=0.02)
    assert rep.total_fees_paid == pytest.approx(6.0)
    assert rep.total_slippage_cost == pytest.approx(1.5)
    assert "trend_following" in rep.by_strategy
    assert "BTCUSDT" in rep.by_symbol
    assert "LONG" in rep.by_direction
    assert "high (>=0.78)" in rep.by_confidence_range
    assert rep.by_strategy["trend_following"].sample_warning is not None
