"""Phase 43 tests for combined-analysis symbol and timeframe consistency validation."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import analyze_combined


def _write_up_csv(path: Path, count: int = 80) -> None:
    start = datetime(2026, 3, 1, tzinfo=UTC)
    price = 100.0
    rows: list[dict[str, object]] = []
    for i in range(count):
        wiggle = 0.25 if i % 4 == 0 else 0.0
        o = price
        c = price + 0.8 - wiggle
        h = max(o, c) + 0.6
        low_p = min(o, c) - 0.5
        rows.append(
            {
                "timestamp": (start + timedelta(hours=i)).isoformat(),
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(low_p, 4),
                "close": round(c, 4),
                "volume": 1200.0 + i * 20.0,
            }
        )
        price = c
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_combined_matching_and_safe_alias_normalization(tmp_path: Path) -> None:
    csv_path = tmp_path / "btc.csv"
    _write_up_csv(csv_path)

    # Exact match
    res_exact = analyze_combined(
        csv_path,
        {
            "symbol": "BTCUSDT",
            "timeframe": "1h",
            "trend_direction": "bullish",
            "direction": "BUY",
        },
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    comp_exact = res_exact["combined_comparison"]
    assert comp_exact["symbol_match_status"] == "matched"
    assert comp_exact["timeframe_match_status"] == "matched"
    assert comp_exact["symbol_mismatch"] is False
    assert comp_exact["timeframe_mismatch"] is False
    assert res_exact["signal"]["direction"] == "BUY"

    # Safe format normalization: BINANCE:BTC/USDT + 60m vs btc-usdt + 1H
    res_alias = analyze_combined(
        csv_path,
        {
            "symbol": "BINANCE:BTC/USDT",
            "timeframe": "60m",
            "trend_direction": "bullish",
            "direction": "BUY",
        },
        symbol="btc-usdt",
        asset_class="crypto",
        timeframe="1H",
        account_equity=10000.0,
    )
    comp_alias = res_alias["combined_comparison"]
    assert comp_alias["symbol_match_status"] == "matched"
    assert comp_alias["timeframe_match_status"] == "matched"
    assert res_alias["signal"]["direction"] == "BUY"


@pytest.mark.unit
def test_combined_different_symbols_and_timeframes_produce_no_trade(tmp_path: Path) -> None:
    csv_path = tmp_path / "btc.csv"
    _write_up_csv(csv_path)

    # Different symbols (ETHUSDT visual vs BTCUSDT quant)
    res_diff_sym = analyze_combined(
        csv_path,
        {
            "symbol": "ETHUSDT",
            "timeframe": "1h",
            "trend_direction": "bullish",
            "direction": "BUY",
        },
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_diff_sym["combined_comparison"]["symbol_mismatch"] is True
    assert res_diff_sym["combined_comparison"]["symbol_match_status"] == "mismatch"
    assert res_diff_sym["signal"]["direction"] == "NO_TRADE"
    assert res_diff_sym["signal"]["entry_price"] is None
    assert res_diff_sym["signal"]["stop_loss"] is None
    assert res_diff_sym["signal"]["take_profit_1"] is None
    assert res_diff_sym["risk_analysis"]["position_size_units"] is None
    assert res_diff_sym["quantitative_audit"]["proposal_status"] == "rejected_candidate_parameters"
    assert any("symbol_mismatch" in w for w in res_diff_sym["warnings"])

    # BTCUSD vs BTCUSDT must NOT be conflated
    res_usd_vs_usdt = analyze_combined(
        csv_path,
        {"symbol": "BTCUSD", "timeframe": "1h", "direction": "BUY"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
    )
    assert res_usd_vs_usdt["combined_comparison"]["symbol_mismatch"] is True
    assert res_usd_vs_usdt["signal"]["direction"] == "NO_TRADE"

    # Different timeframes (4h visual vs 1h quant)
    res_diff_tf = analyze_combined(
        csv_path,
        {
            "symbol": "BTCUSDT",
            "timeframe": "4h",
            "trend_direction": "bullish",
            "direction": "BUY",
        },
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_diff_tf["combined_comparison"]["timeframe_mismatch"] is True
    assert res_diff_tf["combined_comparison"]["timeframe_match_status"] == "mismatch"
    assert res_diff_tf["signal"]["direction"] == "NO_TRADE"
    assert res_diff_tf["signal"]["entry_price"] is None
    assert any("timeframe_mismatch" in w for w in res_diff_tf["warnings"])


@pytest.mark.unit
def test_combined_missing_visual_quant_symbol_or_timeframe_warns(tmp_path: Path) -> None:
    csv_path = tmp_path / "btc.csv"
    _write_up_csv(csv_path)

    # Missing visual symbol and missing visual timeframe
    res_missing_v = analyze_combined(
        csv_path,
        {"direction": "BUY"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
    )
    comp_v = res_missing_v["combined_comparison"]
    assert comp_v["symbol_match_status"] == "missing_visual"
    assert comp_v["timeframe_match_status"] == "missing_visual"
    assert any("Visual symbol missing" in w for w in res_missing_v["warnings"])
    assert any("Visual timeframe missing" in w for w in res_missing_v["warnings"])

    # Missing quantitative symbol (UNKNOWN)
    res_missing_q = analyze_combined(
        csv_path,
        {"symbol": "BTCUSDT", "timeframe": "1h", "direction": "BUY"},
        symbol="UNKNOWN",
        asset_class="crypto",
        timeframe="1h",
    )
    assert res_missing_q["combined_comparison"]["symbol_match_status"] == "missing_quantitative"
    assert any("Quantitative symbol missing" in w for w in res_missing_q["warnings"])
