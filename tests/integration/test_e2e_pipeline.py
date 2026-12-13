"""End-to-end integration test spanning Layer 1, Layer 2, and Layer 3."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.models import AssetClass, OHLCVBar, OrderSide, Timeframe
from trademind.execution.backtest import BacktestEngine, BacktestOrderIntent
from trademind.execution.monitoring import TradeMonitorService
from trademind.execution.paper import PaperTradingEngine
from trademind.intelligence.signals import (
    InstrumentSpec,
    PortfolioState,
    TradeSignalGenerator,
)
from trademind.intelligence.strategy import (
    AccountConstraints,
    AnalysisRequest,
    CentralIntelligenceEngine,
    TradeDecision,
    TradingStyle,
)
from trademind.knowledge import FileSystemKnowledgeRepository


@pytest.mark.integration
def test_end_to_end_three_layer_workflow(repo_root: Path) -> None:
    # Layer 1: Verify knowledge & rules
    kb = FileSystemKnowledgeRepository(repo_root)
    assert len(kb.list_modules()) == 25
    assert "analysis_rules" in kb.list_rules()

    # Layer 2: Run 18-step pipeline -> 22-field signal
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    offsets = [0, 2, 4, 2, 1, 3, 6, 4, 3, 5, 8, 6, 5, 7, 10]
    bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=base_ts + timedelta(hours=i),
            open=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0,
            high=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 + 2.5,
            low=100.0 + offsets[i % len(offsets)] + (i // len(offsets)) * 6.0 - 0.5,
            close=100.0
            + offsets[i % len(offsets)]
            + (i // len(offsets)) * 6.0
            + (4.0 if i == 34 else 1.5),
            volume=4000.0 if i == 34 else 1500.0,
        )
        for i in range(35)
    ]

    req = AnalysisRequest(
        symbol="BTCUSDT",
        market=AssetClass.CRYPTO,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        account=AccountConstraints(account_equity=100_000.0, max_risk_per_trade_pct=1.0),
        analysis_date=bars[-1].timestamp + timedelta(hours=1),
    )
    decision = CentralIntelligenceEngine().run(req, ltf_bars=bars)
    assert decision.decision == TradeDecision.LONG

    signal = TradeSignalGenerator().generate_from_decision(
        decision,
        spec=InstrumentSpec(symbol="BTCUSDT", asset_class=AssetClass.CRYPTO),
        portfolio=PortfolioState(account_equity=100_000.0),
        exchange_or_provider="simulated_e2e",
    )
    core_sig = signal.to_core_signal()
    assert core_sig is not None

    # Layer 3: Execute in PaperTradingEngine, monitor, and backtest
    paper = PaperTradingEngine(initial_balance=100_000.0)
    fill = paper.execute_signal(core_sig, quantity=10.0)
    assert "SIMULATED" in (fill.message or "")

    monitor = TradeMonitorService()
    monitor.sync_positions(paper.list_positions())
    assert monitor.check_health()["healthy"] is True

    bt_res = BacktestEngine().run(
        bars,
        lambda hist: (
            BacktestOrderIntent(
                side=OrderSide.BUY,
                quantity=10.0,
                stop_loss=hist[-1].close - 2.0,
                take_profit=hist[-1].close + 3.0,
            )
            if len(hist) == 10
            else None
        ),
    )
    assert bt_res.simulated is True
    assert bt_res.metrics.total_trades == 1
