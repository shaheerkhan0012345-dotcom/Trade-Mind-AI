"""Phase 44 tests: missing or ambiguous symbol/timeframe forces NO_TRADE in combined mode."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import analyze_combined, analyze_file


def _write_up_csv(path: Path, count: int = 80) -> None:
    start = datetime(2026, 4, 1, tzinfo=UTC)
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


def _assert_no_trade_cleared(res: dict[str, object]) -> None:
    comp = res["combined_comparison"]
    sig = res["signal"]
    risk = res["risk_analysis"]
    assert isinstance(comp, dict)
    assert isinstance(sig, dict)
    assert isinstance(risk, dict)

    assert comp["recommended_decision"] == "NO_TRADE"
    assert sig["direction"] == "NO_TRADE"
    assert sig["entry_price"] is None
    assert sig["stop_loss"] is None
    assert sig["take_profit_1"] is None
    assert sig["take_profit_2"] is None
    assert sig["take_profit_3"] is None
    assert risk["position_size_units"] is None
    assert risk["risk_amount"] is None
    assert risk["stop_distance"] is None

    audit = res.get("quantitative_audit")
    assert isinstance(audit, dict)
    assert audit["proposal_status"] == "rejected_candidate_parameters"
    assert audit["approved"] is False
    assert audit["signal"]["direction"] == "BUY"
    assert audit["signal"]["entry_price"] is not None


@pytest.mark.unit
@pytest.mark.parametrize(
    ("visual", "q_symbol", "q_tf", "expected_sym_status", "expected_tf_status"),
    [
        # Missing visual symbol
        (
            {"timeframe": "1h", "direction": "BUY", "trend_direction": "bullish"},
            "BTCUSDT",
            "1h",
            "missing_visual",
            "matched",
        ),
        # Missing quantitative symbol
        (
            {
                "symbol": "BTCUSDT",
                "timeframe": "1h",
                "direction": "BUY",
                "trend_direction": "bullish",
            },
            "UNKNOWN",
            "1h",
            "missing_quantitative",
            "matched",
        ),
        # Missing visual timeframe (exact Phase 44 reproduced scenario)
        (
            {"symbol": "BTCUSDT", "direction": "BUY", "trend_direction": "bullish"},
            "BTCUSDT",
            "1h",
            "matched",
            "missing_visual",
        ),
        # Missing quantitative timeframe
        (
            {
                "symbol": "BTCUSDT",
                "timeframe": "1h",
                "direction": "BUY",
                "trend_direction": "bullish",
            },
            "BTCUSDT",
            "UNKNOWN",
            "matched",
            "missing_quantitative",
        ),
        # Both symbol and timeframe missing
        (
            {"direction": "BUY", "trend_direction": "bullish"},
            "UNKNOWN",
            "",
            "missing_both",
            "missing_both",
        ),
    ],
)
def test_missing_context_forces_no_trade_and_clears_levels(
    tmp_path: Path,
    visual: dict[str, object],
    q_symbol: str,
    q_tf: str,
    expected_sym_status: str,
    expected_tf_status: str,
) -> None:
    csv_path = tmp_path / "btc.csv"
    _write_up_csv(csv_path)

    res = analyze_combined(
        csv_path,
        visual,
        symbol=q_symbol,
        asset_class="crypto",
        timeframe=q_tf,
        account_equity=10000.0,
    )
    _assert_no_trade_cleared(res)
    assert res["combined_comparison"]["symbol_match_status"] == expected_sym_status
    assert res["combined_comparison"]["timeframe_match_status"] == expected_tf_status


@pytest.mark.unit
def test_ambiguous_context_and_btcusd_vs_btcusdt_never_match(tmp_path: Path) -> None:
    csv_path = tmp_path / "btc.csv"
    _write_up_csv(csv_path)

    # Ambiguous timeframe on both sides ("intraday") must NOT be treated as a match
    res_ambig_tf = analyze_combined(
        csv_path,
        {"symbol": "BTCUSDT", "timeframe": "intraday", "direction": "BUY"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="intraday",
        account_equity=10000.0,
    )
    _assert_no_trade_cleared(res_ambig_tf)
    assert res_ambig_tf["combined_comparison"]["timeframe_match_status"] == "missing_both"

    # Ambiguous symbol ("BTCUSDT or ETHUSDT")
    res_ambig_sym = analyze_combined(
        csv_path,
        {"symbol": "BTCUSDT or ETHUSDT", "timeframe": "1h", "direction": "BUY"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    _assert_no_trade_cleared(res_ambig_sym)
    assert res_ambig_sym["combined_comparison"]["symbol_match_status"] == "missing_visual"

    # BTCUSD vs BTCUSDT must not be conflated
    res_usd = analyze_combined(
        csv_path,
        {"symbol": "BTCUSD", "timeframe": "1h", "direction": "BUY"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    _assert_no_trade_cleared(res_usd)
    assert res_usd["combined_comparison"]["symbol_mismatch"] is True


@pytest.mark.unit
def test_valid_matching_context_and_quant_only_remain_functional(tmp_path: Path) -> None:
    csv_path = tmp_path / "btc.csv"
    _write_up_csv(csv_path)

    # Valid combined match with safe normalization
    res_ok = analyze_combined(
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
    assert res_ok["signal"]["direction"] == "BUY"
    assert res_ok["signal"]["entry_price"] is not None
    assert res_ok["signal"]["stop_loss"] is not None
    assert res_ok["risk_analysis"]["position_size_units"] > 0

    # Quantitative-only remains functional
    res_quant = analyze_file(
        csv_path,
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_quant["signal"]["direction"] == "BUY"
