"""Unit tests for BacktestEngine, PaperTradingEngine, Monitoring, Brokers, and LiveExecutor."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from trademind.core.config import ExecutionSettings
from trademind.core.exceptions import (
    LiveExecutionUnauthorizedError,
    OrderValidationError,
    RiskLimitExceededError,
)
from trademind.core.interfaces import BrokerAdapter, ExecutionEngine, TradeMonitor
from trademind.core.models import (
    OHLCVBar,
    OrderRequest,
    OrderSide,
    OrderStatus,
    SignalDirection,
    Timeframe,
    TradeSignal,
)
from trademind.execution.backtest import BacktestConfig, BacktestEngine, BacktestOrderIntent
from trademind.execution.brokers import AlpacaBrokerAdapter, CCXTBrokerAdapter
from trademind.execution.live import AuthorizedLiveExecutor, LiveExecutionPermissions
from trademind.execution.monitoring import AlertSeverity, TradeMonitorService
from trademind.execution.paper import PaperTradingEngine


def _sample_bars(count: int = 25) -> list[OHLCVBar]:
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    bars: list[OHLCVBar] = []
    for i in range(count):
        open_p = 100.0 + i * 1.0
        close_p = open_p + 0.8
        bars.append(
            OHLCVBar(
                symbol="AAPL",
                timeframe=Timeframe.D1,
                timestamp=base_ts + timedelta(days=i),
                open=open_p,
                high=close_p + 1.2,
                low=open_p - 0.5,
                close=close_p,
                volume=1000.0,
            )
        )
    return bars


@pytest.mark.unit
def test_backtest_engine_metrics_partial_fills_and_walk_forward() -> None:
    bars = _sample_bars(25)
    engine = BacktestEngine(
        BacktestConfig(
            initial_capital=100_000.0,
            fee_bps_per_side=5.0,
            slippage_bps_per_side=2.0,
            spread_bps=2.0,
            max_bar_volume_participation=0.10,  # Max 100 shares per bar
        )
    )

    def simple_strategy(hist: list[OHLCVBar]) -> BacktestOrderIntent | None:
        if len(hist) % 4 == 0:
            c = hist[-1].close
            return BacktestOrderIntent(
                side=OrderSide.BUY,
                quantity=200.0,  # Will be partially filled at 100.0 due to volume cap
                stop_loss=c - 2.0,
                take_profit=c + 1.5,
            )
        return None

    res = engine.run(bars, simple_strategy)
    assert res.simulated is True
    assert res.bars_processed == 25
    assert res.metrics.total_trades >= 1
    assert all(t.quantity <= 100.0 for t in res.trades)
    assert res.metrics.win_rate >= 0.0
    assert res.metrics.profit_factor >= 0.0

    wf = engine.run_walk_forward(
        bars,
        lambda _train: simple_strategy,
        train_size=10,
        test_size=5,
    )
    assert wf.folds == 3
    assert len(wf.fold_results) == 3


@pytest.mark.unit
def test_paper_trading_engine_and_monitoring() -> None:
    paper = PaperTradingEngine(
        initial_balance=50_000.0, fee_bps_per_side=5.0, slippage_bps_per_side=0.0
    )
    assert isinstance(paper, ExecutionEngine)

    sig = TradeSignal(
        signal_id="sig-1",
        symbol="AAPL",
        direction=SignalDirection.LONG,
        timeframe=Timeframe.H1,
        strategy_name="trend_following",
        entry_price=100.0,
        stop_loss=95.0,
        take_profit=110.0,
        confidence=0.7,
        risk_reward_ratio=2.0,
        generated_at=datetime.now(tz=UTC),
        invalidation_reason="Close below 95",
    )
    order_res = paper.execute_signal(sig, quantity=10.0)
    assert order_res.status == OrderStatus.FILLED
    assert "SIMULATED" in (order_res.message or "")

    # Monitor alerts when price approaches stop-loss and setup is invalidated
    monitor = TradeMonitorService(daily_loss_limit=-500.0, near_stop_threshold_pct=1.0)
    assert isinstance(monitor, TradeMonitor)
    paper.update_market_price("AAPL", 95.5)
    monitor.sync_positions(paper.list_positions(), daily_realized_pnl=0.0)
    mon_rep = monitor.evaluate_positions(invalidated_symbols={"AAPL"})
    alert_types = {a.alert_type for a in mon_rep.alerts}
    assert "setup_invalidated" in alert_types
    assert "stop_loss_near" in alert_types
    assert any(a.severity == AlertSeverity.CRITICAL for a in mon_rep.alerts)
    assert monitor.check_health()["alerts_count"] == 1

    # Daily loss breach makes check_health() unhealthy
    monitor.sync_positions(paper.list_positions(), daily_realized_pnl=-600.0)
    assert monitor.check_health()["healthy"] is False

    # Hit take profit -> closes simulated position
    tp_res = paper.update_market_price("AAPL", 112.0)
    assert tp_res is not None
    assert tp_res.status == OrderStatus.FILLED
    report = paper.portfolio_report()
    assert report.simulated is True
    assert report.open_positions_count == 0
    assert report.closed_trades_count == 1
    assert report.realized_pnl > 0


@pytest.mark.unit
def test_paper_short_accounting_and_backtest_mtm_drawdown() -> None:
    # Paper SHORT accounting: cash + short liability = initial_balance - fees + (entry - exit) * qty
    paper = PaperTradingEngine(
        initial_balance=10_000.0, fee_bps_per_side=0.0, slippage_bps_per_side=0.0
    )
    short_sig = TradeSignal(
        signal_id="sig-short",
        symbol="AAPL",
        direction=SignalDirection.SHORT,
        timeframe=Timeframe.H1,
        strategy_name="trend_following",
        entry_price=100.0,
        stop_loss=110.0,
        take_profit=90.0,
        confidence=0.7,
        risk_reward_ratio=1.0,
        generated_at=datetime.now(tz=UTC),
        invalidation_reason="Above 110",
    )
    paper.execute_signal(short_sig, quantity=10.0)
    paper.update_market_price("AAPL", 95.0)
    mid_rep = paper.portfolio_report()
    assert mid_rep.unrealized_pnl == 50.0
    assert mid_rep.total_equity == 10_050.0

    # Backtest mark-to-market drawdown captures open-position dip before recovery
    base_ts = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    bars = [
        OHLCVBar(
            symbol="T",
            timeframe=Timeframe.D1,
            timestamp=base_ts,
            open=100,
            high=101,
            low=99,
            close=100,
            volume=1000,
        ),
        OHLCVBar(
            symbol="T",
            timeframe=Timeframe.D1,
            timestamp=base_ts + timedelta(days=1),
            open=100,
            high=101,
            low=96,
            close=96,
            volume=1000,
        ),
        OHLCVBar(
            symbol="T",
            timeframe=Timeframe.D1,
            timestamp=base_ts + timedelta(days=2),
            open=96,
            high=106,
            low=95.5,
            close=105,
            volume=1000,
        ),
    ]
    bt = BacktestEngine(
        BacktestConfig(
            initial_capital=10_000.0,
            fee_bps_per_side=0.0,
            slippage_bps_per_side=0.0,
            spread_bps=0.0,
            max_bar_volume_participation=1.0,
        )
    )
    res = bt.run(
        bars,
        lambda h: (
            BacktestOrderIntent(
                side=OrderSide.BUY, quantity=100.0, stop_loss=90.0, take_profit=105.0
            )
            if len(h) == 1
            else None
        ),
    )
    # Bar 1 closes at 96 -> unrealized -400 (-4.0% drawdown) before TP hits on Bar 2
    assert res.metrics.max_drawdown_pct >= 4.0


@pytest.mark.unit
def test_broker_adapters_and_authorized_live_executor() -> None:
    def alpaca_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v2/account":
            return httpx.Response(
                200, json={"cash": "25000", "equity": "25000", "buying_power": "25000"}
            )
        if req.url.path == "/v2/positions":
            return httpx.Response(200, json=[])
        if req.url.path == "/v2/orders" and req.method == "POST":
            return httpx.Response(
                200,
                json={
                    "id": "ord-1",
                    "client_order_id": "cid-1",
                    "symbol": "AAPL",
                    "status": "filled",
                    "filled_qty": "10",
                    "filled_avg_price": "100.0",
                },
            )
        if req.url.path == "/v2/orders/ord-1":
            return httpx.Response(
                200,
                json={
                    "id": "ord-1",
                    "client_order_id": "cid-1",
                    "symbol": "AAPL",
                    "status": "filled",
                    "filled_qty": "10",
                    "filled_avg_price": "100.0",
                },
            )
        return httpx.Response(404)

    # Read-only by default blocks order submission
    ro_alpaca = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=True,
        read_only=True,
        transport=httpx.MockTransport(alpaca_handler),
    )
    assert isinstance(ro_alpaca, BrokerAdapter)
    order = OrderRequest(
        client_order_id="cid-1", symbol="AAPL", side=OrderSide.BUY, quantity=10.0, stop_loss=95.0
    )
    with pytest.raises(LiveExecutionUnauthorizedError):
        ro_alpaca.submit_order(order)
    ro_alpaca.close()

    # CCXT sandbox & read-only check
    class DummyCCXT:
        def __init__(self) -> None:
            self.sandbox = False

        def set_sandbox_mode(self, enabled: bool) -> None:
            self.sandbox = enabled

        def fetch_balance(self) -> dict[str, Any]:
            return {"USDT": {"free": 5000.0, "total": 5000.0}}

        def create_order(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return {"id": "ccxt-1", "status": "closed", "filled": 1.0, "average": 100.0}

        def fetch_order(self, id: str, symbol: str | None = None) -> dict[str, Any]:
            return {"id": id, "symbol": symbol, "status": "closed", "filled": 1.0, "average": 100.0}

        def cancel_order(self, id: str, symbol: str | None = None) -> dict[str, Any]:
            return {"id": id}

    ccxt_client = DummyCCXT()
    ccxt_adapter = CCXTBrokerAdapter(ccxt_client, sandbox=True, read_only=True)
    assert ccxt_client.sandbox is True
    assert ccxt_adapter.get_account_balance()["cash"] == 5000.0
    with pytest.raises(LiveExecutionUnauthorizedError):
        ccxt_adapter.submit_order(order)

    # AuthorizedLiveExecutor safety gates
    live_alpaca = AlpacaBrokerAdapter(
        api_key="k",
        api_secret="s",
        paper=False,
        read_only=False,
        transport=httpx.MockTransport(alpaca_handler),
    )
    settings_live = ExecutionSettings(mode="live", live_trading_enabled=True)
    perms = LiveExecutionPermissions(
        explicit_user_authorization=True,
        allow_live_orders=True,
        require_order_confirmation=True,
        max_order_notional_usd=5_000.0,
    )
    executor = AuthorizedLiveExecutor(broker=live_alpaca, settings=settings_live, permissions=perms)

    # Unconfirmed order -> blocked
    with pytest.raises(LiveExecutionUnauthorizedError, match="confirmation"):
        executor.submit_order(order, reference_price=100.0, user_confirmed=False)

    # Exceeds max_order_notional_usd -> blocked
    big_order = OrderRequest(
        client_order_id="cid-big", symbol="AAPL", side=OrderSide.BUY, quantity=100.0, stop_loss=95.0
    )
    with pytest.raises(RiskLimitExceededError, match="max_order_notional_usd"):
        executor.submit_order(big_order, reference_price=100.0, user_confirmed=True)

    # Valid confirmed order -> succeeds and logs audit entry
    res = executor.submit_order(order, reference_price=100.0, user_confirmed=True)
    assert res.status == OrderStatus.FILLED
    assert len(executor.audit_log) >= 2

    # Duplicate client_order_id -> blocked
    with pytest.raises(OrderValidationError, match="Duplicate"):
        executor.submit_order(order, reference_price=100.0, user_confirmed=True)

    # Kill switch -> blocks all subsequent orders
    executor.activate_kill_switch("Emergency halt")
    order2 = OrderRequest(
        client_order_id="cid-2", symbol="AAPL", side=OrderSide.BUY, quantity=5.0, stop_loss=95.0
    )
    with pytest.raises(LiveExecutionUnauthorizedError, match="Kill switch"):
        executor.submit_order(order2, reference_price=100.0, user_confirmed=True)
    _ = AlertSeverity.CRITICAL
    live_alpaca.close()
