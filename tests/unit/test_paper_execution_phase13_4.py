"""Deterministic isolated tests for Phase 13.4 Paper Trading Execution Engine."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trademind.core.exceptions import PaperTradingError
from trademind.core.models import OrderRequest, OrderSide, OrderStatus, OrderType
from trademind.execution.paper import PaperTradingEngine


@pytest.mark.unit
def test_buy_sell_market_orders_fees_slippage_and_accounting() -> None:
    eng = PaperTradingEngine(
        initial_balance=10_000.0,
        fee_bps_per_side=10.0,  # 0.10%
        slippage_bps_per_side=10.0,  # 0.10%
        allow_short=True,
    )
    # 1. Valid BUY market order
    res_buy = eng.submit_order(
        OrderRequest(
            client_order_id="c1",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=1.0,
            stop_loss=950.0,
            take_profit=1200.0,
            signal_id="sig-1",
        ),
        reference_price=1000.0,
    )
    assert res_buy.status == OrderStatus.FILLED
    # Slippage: 1000 * 1.001 = 1001.0; Fee: 1001.0 * 0.001 = 1.001
    assert res_buy.average_fill_price == pytest.approx(1001.0)
    rep = eng.portfolio_report()
    assert rep.cash_balance == pytest.approx(10_000.0 - 1001.0 - 1.001, abs=0.01)
    assert rep.total_equity == pytest.approx(10_000.0 - 1.001, abs=0.01)
    assert rep.order_history[-1].fees == pytest.approx(1.001, abs=1e-4)
    assert rep.order_history[-1].slippage == pytest.approx(1.0, abs=1e-4)

    # Close BUY at 1100
    eng.close_position("BTCUSDT", exit_price=1100.0, reason="manual_close")
    rep_closed = eng.portfolio_report()
    assert rep_closed.open_positions_count == 0
    assert rep_closed.closed_trades_count == 1
    assert rep_closed.trade_history[0].holding_duration_seconds is not None
    assert rep_closed.total_equity == pytest.approx(rep_closed.cash_balance, abs=0.01)

    # 2. Valid SELL market order (short)
    res_sell = eng.submit_order(
        OrderRequest(
            client_order_id="c2",
            symbol="ETHUSDT",
            side=OrderSide.SELL,
            order_type=OrderType.MARKET,
            quantity=2.0,
            stop_loss=550.0,
            take_profit=400.0,
            signal_id="sig-2",
        ),
        reference_price=500.0,
    )
    assert res_sell.status == OrderStatus.FILLED
    # Slippage on SELL: 500 * 0.999 = 499.5
    assert res_sell.average_fill_price == pytest.approx(499.5)
    rep_short = eng.portfolio_report()
    # Equity remains consistent: cash + (-short_market_val) == initial + prior_pnl - short_entry_fee
    assert rep_short.total_equity < rep_short.cash_balance
    eng.close_position("ETHUSDT", exit_price=450.0, reason="take_profit")
    assert eng.portfolio_report().realized_pnl > 0


@pytest.mark.unit
def test_limit_order_maker_fill_reserved_capital_and_expiry() -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    eng = PaperTradingEngine(
        initial_balance=5_000.0,
        fee_bps_per_side=10.0,
        maker_fee_bps_per_side=2.0,
        slippage_bps_per_side=10.0,
    )
    # Resting BUY limit order at 1000 * 2 = 2000 reserved
    lim = eng.submit_order(
        OrderRequest(
            client_order_id="lim-1",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=2.0,
            limit_price=1000.0,
            stop_loss=900.0,
            take_profit=1200.0,
            signal_id="sig-lim-1",
        ),
        expires_at=now + timedelta(hours=2),
    )
    assert lim.status == OrderStatus.SUBMITTED
    rep = eng.portfolio_report()
    assert rep.reserved_capital == pytest.approx(2000.0)
    assert rep.available_cash == pytest.approx(3000.0)

    # Bar above limit -> does not fill
    res_miss = eng.process_market_bar("BTCUSDT", high=1050.0, low=1010.0, close=1020.0, now=now)
    assert res_miss == []
    assert len(eng.list_pending_orders()) == 1

    # Bar touches limit -> maker fill at 1000.0 (no slippage, 2 bps maker fee = 0.4)
    res_hit = eng.process_market_bar(
        "BTCUSDT", high=1020.0, low=995.0, close=1010.0, now=now + timedelta(minutes=30)
    )
    assert len(res_hit) == 1
    assert res_hit[0].status == OrderStatus.FILLED
    assert res_hit[0].average_fill_price == pytest.approx(1000.0)
    assert eng.portfolio_report().total_fees_paid == pytest.approx(0.4, abs=1e-4)

    # Expired limit order
    exp_ord = eng.submit_order(
        OrderRequest(
            client_order_id="lim-exp",
            symbol="ETHUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=1.0,
            limit_price=400.0,
        ),
        expires_at=now + timedelta(hours=1),
    )
    exp_res = eng.process_market_bar(
        "ETHUSDT", high=450.0, low=420.0, close=430.0, now=now + timedelta(hours=2)
    )
    assert exp_res[0].order_id == exp_ord.order_id
    assert exp_res[0].status == OrderStatus.EXPIRED


@pytest.mark.unit
def test_validation_rejections_duplicate_partial_fill_sl_tp() -> None:
    eng = PaperTradingEngine(
        initial_balance=1_000.0,
        fee_bps_per_side=0.0,
        slippage_bps_per_side=0.0,
        allow_short=False,
        max_open_positions=1,
    )
    # Insufficient capital
    with pytest.raises(PaperTradingError, match="Insufficient"):
        eng.submit_order(
            OrderRequest(
                client_order_id="bad-cap",
                symbol="BTCUSDT",
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=2.0,
            ),
            reference_price=1000.0,
        )
    assert eng.portfolio_report().order_history[-1].status == OrderStatus.REJECTED

    # Invalid stop loss (BUY SL >= entry)
    with pytest.raises(PaperTradingError, match="stop-loss"):
        eng.submit_order(
            OrderRequest(
                client_order_id="bad-sl",
                symbol="BTCUSDT",
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=0.5,
                stop_loss=1100.0,
            ),
            reference_price=1000.0,
        )

    # Invalid take profit (BUY TP <= entry)
    with pytest.raises(PaperTradingError, match="take-profit"):
        eng.submit_order(
            OrderRequest(
                client_order_id="bad-tp",
                symbol="BTCUSDT",
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=0.5,
                take_profit=900.0,
            ),
            reference_price=1000.0,
        )

    # Short disabled
    with pytest.raises(PaperTradingError, match="Short selling is disabled"):
        eng.submit_order(
            OrderRequest(
                client_order_id="no-short",
                symbol="BTCUSDT",
                side=OrderSide.SELL,
                order_type=OrderType.MARKET,
                quantity=0.5,
            ),
            reference_price=1000.0,
        )

    # Partial fill
    part = eng._open_position(
        symbol="BTCUSDT",
        side=OrderSide.BUY,
        quantity=1.0,
        ref_price=500.0,
        stop_loss=450.0,
        take_profit=600.0,
        client_order_id="part-1",
        signal_id="sig-dup",
        fill_ratio=0.5,
    )
    assert part.status == OrderStatus.PARTIALLY_FILLED
    assert part.filled_quantity == pytest.approx(0.5)

    # Max open positions limit (1) blocks second symbol
    with pytest.raises(PaperTradingError, match="Maximum open"):
        eng.submit_order(
            OrderRequest(
                client_order_id="max-pos",
                symbol="ETHUSDT",
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=0.1,
            ),
            reference_price=100.0,
        )

    # Stop-loss execution
    sl_hit = eng.update_market_price("BTCUSDT", 440.0)
    assert sl_hit is not None
    assert "stop_loss" in sl_hit.message

    # Duplicate signal_id prevention even after position closed
    with pytest.raises(PaperTradingError, match="Duplicate signal_id"):
        eng.submit_order(
            OrderRequest(
                client_order_id="dup-1",
                symbol="BTCUSDT",
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=0.1,
                signal_id="sig-dup",
            ),
            reference_price=500.0,
        )

    # Take-profit execution
    eng.submit_order(
        OrderRequest(
            client_order_id="tp-test",
            symbol="ETHUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=1.0,
            stop_loss=90.0,
            take_profit=120.0,
        ),
        reference_price=100.0,
    )
    tp_hit = eng.update_market_price("ETHUSDT", 125.0)
    assert tp_hit is not None
    assert "take_profit" in tp_hit.message


@pytest.mark.unit
def test_restart_recovery_and_corrupted_state_protection(tmp_path: Path) -> None:
    state_path = tmp_path / "paper_state.json"
    eng = PaperTradingEngine(
        initial_balance=10_000.0, fee_bps_per_side=0.0, slippage_bps_per_side=0.0
    )
    eng.submit_order(
        OrderRequest(
            client_order_id="r1",
            symbol="BTCUSDT",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=1.0,
            stop_loss=900.0,
            take_profit=1200.0,
            signal_id="sig-rec-1",
        ),
        reference_price=1000.0,
    )
    eng.save_state(state_path)
    # Second save creates .bak
    eng.update_market_price("BTCUSDT", 1050.0)
    eng.save_state(state_path)
    assert state_path.with_suffix(".json.bak").is_file()

    # Corrupt primary JSON -> recovers cleanly from .bak
    state_path.write_text("{corrupted json", encoding="utf-8")
    recovered = PaperTradingEngine.load_state(state_path)
    assert recovered.portfolio_report().open_positions_count == 1
    assert "sig-rec-1" in recovered._executed_signal_ids

    # Corrupt both primary and backup -> raises instead of silently resetting balance
    state_path.with_suffix(".json.bak").write_text("bad", encoding="utf-8")
    with pytest.raises(PaperTradingError, match="Failed to load paper trading state"):
        PaperTradingEngine.load_state(state_path)
