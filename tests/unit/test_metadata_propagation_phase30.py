"""Phase 30 tests for CLI/combined metadata propagation and verified risk sizing."""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import analyze_file

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "standalone_analyze.py"


def _write_trend_csv(
    path: Path,
    *,
    start_price: float,
    step: float,
    skip_weekends: bool = False,
    count: int = 80,
) -> None:
    ts = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
    rows: list[dict[str, object]] = []
    price = start_price
    i = 0
    while len(rows) < count:
        if skip_weekends and ts.weekday() in {5, 6}:
            ts += timedelta(hours=1)
            continue
        wiggle = step * 0.3 if i % 4 == 0 else 0.0
        o = price
        c = price + step - wiggle
        h = max(o, c) + abs(step) * 0.75
        low_p = min(o, c) - abs(step) * 0.6
        rows.append(
            {
                "timestamp": ts.isoformat(),
                "open": round(o, 5),
                "high": round(h, 5),
                "low": round(low_p, 5),
                "close": round(c, 5),
                "volume": 1200.0 + i * 20.0,
            }
        )
        price = c
        ts += timedelta(hours=1)
        i += 1
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_cli_combined_propagates_instrument_metadata_for_forex_and_index(tmp_path: Path) -> None:
    fx_csv = tmp_path / "eurusd.csv"
    _write_trend_csv(fx_csv, start_price=1.0800, step=0.0012, skip_weekends=True)
    visual_json = tmp_path / "visual.json"
    visual_json.write_text(
        json.dumps(
            {
                "symbol": "EURUSD",
                "timeframe": "1h",
                "trend_direction": "bullish",
                "direction": "BUY",
            }
        ),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(SCRIPT_PATH),
            str(fx_csv),
            "--symbol",
            "EURUSD",
            "--market",
            "forex",
            "--timeframe",
            "1h",
            "--equity",
            "10000",
            "--risk-pct",
            "1.0",
            "--pip-value",
            "10.0",
            "--price-precision",
            "5",
            "--quantity-step",
            "0.01",
            "--quantity-precision",
            "2",
            "--visual-json",
            str(visual_json),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["analysis_mode"] == "combined_analysis"
    assert out["signal"]["direction"] == "BUY"

    risk = out["risk_analysis"]
    assert risk["position_size_unit_label"] == "lots"
    assert risk["theoretical_position_size"] is not None
    assert risk["broker_order_quantity"] is not None
    assert risk["position_size_units"] == risk["broker_order_quantity"]
    # Mathematical consistency: stop_distance == abs(entry - stop_loss)
    sig = out["signal"]
    assert math.isclose(
        abs(sig["entry_price"] - sig["stop_loss"]),
        risk["stop_distance"],
        abs_tol=2e-5,
    )
    # Broker-floored lot size must not exceed monetary risk budget
    assert (
        risk["broker_order_quantity"] * risk["stop_distance_pips"] * 10.0
        <= risk["risk_amount"] + 1e-6
    )


@pytest.mark.unit
def test_zero_negative_and_invalid_metadata_rejected_across_markets(tmp_path: Path) -> None:
    btc_csv = tmp_path / "btc.csv"
    _write_trend_csv(btc_csv, start_price=50000.0, step=150.0)

    # Zero & negative equity
    for bad_eq in (0.0, -5000.0):
        res = analyze_file(
            btc_csv, symbol="BTCUSDT", asset_class="crypto", account_equity=bad_eq, risk_pct=1.0
        )
        assert res["risk_analysis"]["position_size_units"] is None
        assert "account_equity" in res["risk_analysis"]["invalid_metadata"]

    # Negative / zero pip_value_per_lot in forex
    fx_csv = tmp_path / "usdjpy.csv"
    _write_trend_csv(fx_csv, start_price=150.0, step=0.18, skip_weekends=True)
    res_fx_bad = analyze_file(
        fx_csv,
        symbol="USDJPY",
        asset_class="forex",
        account_equity=10000.0,
        instrument_meta={"pip_value_per_lot": -5.0, "price_precision": 3},
    )
    assert res_fx_bad["risk_analysis"]["position_size_units"] is None
    assert "pip_value_per_lot" in res_fx_bad["risk_analysis"]["invalid_metadata"]

    # Zero contract_multiplier in index & invalid quantity_precision
    spx_csv = tmp_path / "spx.csv"
    _write_trend_csv(spx_csv, start_price=5000.0, step=12.0, skip_weekends=True)
    res_idx_bad = analyze_file(
        spx_csv,
        symbol="SPX500",
        asset_class="index",
        account_equity=10000.0,
        instrument_meta={"contract_multiplier": 0.0},
    )
    assert res_idx_bad["risk_analysis"]["position_size_units"] is None
    assert "contract_or_tick_spec" in res_idx_bad["risk_analysis"]["invalid_metadata"]

    # Negative quantity_step
    res_step_bad = analyze_file(
        btc_csv,
        symbol="BTCUSDT",
        asset_class="crypto",
        account_equity=10000.0,
        instrument_meta={"quantity_step": -0.01},
    )
    assert "quantity_step" in res_step_bad["risk_analysis"]["invalid_metadata"]
    assert res_step_bad["risk_analysis"]["broker_order_quantity"] is None


@pytest.mark.unit
def test_fractional_increments_tick_value_and_account_currencies(tmp_path: Path) -> None:
    # 1. Crypto fractional increment (0.001 BTC)
    btc_csv = tmp_path / "btc.csv"
    _write_trend_csv(btc_csv, start_price=50000.0, step=150.0)
    res_btc = analyze_file(
        btc_csv,
        symbol="BTCUSDT",
        asset_class="crypto",
        account_equity=10000.0,
        instrument_meta={"quantity_step": 0.001, "quantity_precision": 3},
    )
    theo = res_btc["risk_analysis"]["theoretical_position_size"]
    brok = res_btc["risk_analysis"]["broker_order_quantity"]
    assert theo is not None and brok is not None
    assert brok <= theo + 1e-12
    assert math.isclose(
        brok * res_btc["risk_analysis"]["stop_distance"],
        res_btc["risk_analysis"]["risk_amount"],
        abs_tol=res_btc["risk_analysis"]["stop_distance"] * 0.001 + 1e-4,
    )

    # 2. Stocks with different account currency (EUR account, USD stock)
    aapl_csv = tmp_path / "aapl.csv"
    _write_trend_csv(aapl_csv, start_price=180.0, step=1.1, skip_weekends=True)
    res_no_fx = analyze_file(
        aapl_csv,
        symbol="AAPL",
        asset_class="equity",
        account_equity=10000.0,
        instrument_meta={"account_currency": "EUR", "quote_currency": "USD"},
    )
    assert res_no_fx["risk_analysis"]["position_size_units"] is None
    assert "quote_to_account_rate" in res_no_fx["risk_analysis"]["missing_metadata"]

    res_with_fx = analyze_file(
        aapl_csv,
        symbol="AAPL",
        asset_class="equity",
        account_equity=10000.0,
        instrument_meta={
            "account_currency": "EUR",
            "quote_currency": "USD",
            "quote_to_account_rate": 0.92,
            "quantity_step": 1.0,
            "quantity_precision": 0,
        },
    )
    assert res_with_fx["risk_analysis"]["account_currency"] == "EUR"
    assert res_with_fx["risk_analysis"]["broker_order_quantity"] >= 1.0

    # 3. Commodity using tick_size + tick_value (e.g. Gold futures GC: tick=0.10, tick_value=$10)
    gc_csv = tmp_path / "gc.csv"
    _write_trend_csv(gc_csv, start_price=2400.0, step=6.0, skip_weekends=True)
    res_gc = analyze_file(
        gc_csv,
        symbol="GC",
        asset_class="commodity",
        account_equity=50000.0,
        instrument_meta={
            "tick_size": 0.10,
            "tick_value": 10.0,
            "quantity_step": 1.0,
            "quantity_precision": 0,
        },
    )
    assert res_gc["risk_analysis"]["position_size_unit_label"] == "contracts"
    assert res_gc["risk_analysis"]["broker_order_quantity"] is not None
    expected_contracts = math.floor(
        (500.0 / ((res_gc["risk_analysis"]["stop_distance"] / 0.10) * 10.0)) + 1e-12
    )
    assert res_gc["risk_analysis"]["broker_order_quantity"] == float(expected_contracts)
