"""Phase 29 tests for combined-analysis signal consistency and conflict clearing."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import analyze_combined, select_analysis_mode


def _write_trend_csv(path: Path, *, direction: str, count: int = 80) -> None:
    start = datetime(2026, 2, 1, tzinfo=UTC)
    price = 100.0 if direction == "up" else 200.0
    rows: list[dict[str, object]] = []
    for i in range(count):
        step = 0.8 if direction == "up" else -0.8
        wiggle = (0.25 if i % 4 == 0 else 0.0) * (1.0 if direction == "up" else -1.0)
        o = price
        c = max(10.0, price + step - wiggle)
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


def _assert_cleared_no_trade(res: dict[str, object], *, expected_quant_dir: str | None) -> None:
    sig = res["signal"]
    risk = res["risk_analysis"]
    report = str(res["readable_report"])
    assert isinstance(sig, dict)
    assert isinstance(risk, dict)

    assert sig["direction"] == "NO_TRADE"
    assert sig["entry_price"] is None
    assert sig["stop_loss"] is None
    assert sig["take_profit_1"] is None
    assert sig["take_profit_2"] is None
    assert sig["take_profit_3"] is None
    assert sig["risk_reward_ratio"] is None
    assert sig["confidence_score"] == 0.0
    assert risk["position_size_units"] is None
    assert risk["risk_amount"] is None
    assert risk["stop_distance"] is None

    # Readable report must agree with cleared JSON fields
    assert "8. **Entry**: `None`" in report
    assert "9. **Stop loss**: `None`" in report
    assert "15. **Final result**: `NO_TRADE`" in report

    if expected_quant_dir is not None:
        audit = res.get("quantitative_audit")
        assert isinstance(audit, dict)
        assert audit["proposal_status"] == "rejected_candidate_parameters"
        assert audit["approved"] is False
        assert audit["signal"]["direction"] == expected_quant_dir
        assert audit["signal"]["entry_price"] is not None
        assert audit["signal"]["stop_loss"] is not None
        assert audit["risk_analysis"]["position_size_units"] is not None


@pytest.mark.unit
def test_combined_buy_buy_and_sell_sell_agreements(tmp_path: Path) -> None:
    up_csv = tmp_path / "up.csv"
    dn_csv = tmp_path / "dn.csv"
    _write_trend_csv(up_csv, direction="up")
    _write_trend_csv(dn_csv, direction="down")

    res_buy = analyze_combined(
        up_csv,
        {
            "symbol": "BTCUSDT",
            "timeframe": "1h",
            "trend_direction": "bullish",
            "market_structure": "bullish",
            "momentum": "bullish",
            "direction": "BUY",
        },
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_buy["signal"]["direction"] == "BUY"
    assert res_buy["signal"]["entry_price"] is not None
    assert res_buy["signal"]["stop_loss"] < res_buy["signal"]["entry_price"]
    assert res_buy["risk_analysis"]["position_size_units"] > 0
    assert "quantitative_audit" not in res_buy

    res_sell = analyze_combined(
        dn_csv,
        {
            "symbol": "BTCUSDT",
            "timeframe": "1h",
            "trend_direction": "bearish",
            "market_structure": "bearish",
            "momentum": "bearish",
            "direction": "SELL",
        },
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_sell["signal"]["direction"] == "SELL"
    assert res_sell["signal"]["entry_price"] is not None
    assert res_sell["signal"]["stop_loss"] > res_sell["signal"]["entry_price"]
    assert res_sell["risk_analysis"]["position_size_units"] > 0
    assert "quantitative_audit" not in res_sell


@pytest.mark.unit
def test_combined_buy_sell_and_sell_buy_disagreements_clear_trade_fields(tmp_path: Path) -> None:
    up_csv = tmp_path / "up.csv"
    dn_csv = tmp_path / "dn.csv"
    _write_trend_csv(up_csv, direction="up")
    _write_trend_csv(dn_csv, direction="down")

    # Quantitative BUY + Visual SELL -> NO_TRADE (never flips BUY to SELL)
    res_bs = analyze_combined(
        up_csv,
        {"trend_direction": "bearish", "direction": "SELL"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    _assert_cleared_no_trade(res_bs, expected_quant_dir="BUY")

    # Quantitative SELL + Visual BUY -> NO_TRADE (never flips SELL to BUY)
    res_sb = analyze_combined(
        dn_csv,
        {"trend_direction": "bullish", "direction": "BUY"},
        symbol="BTCUSDT",
        asset_class="crypto",
        timeframe="1h",
        account_equity=10000.0,
    )
    _assert_cleared_no_trade(res_sb, expected_quant_dir="SELL")


@pytest.mark.unit
def test_combined_insufficient_missing_invalid_visual_and_no_trade_cases(tmp_path: Path) -> None:
    up_csv = tmp_path / "up.csv"
    dn_csv = tmp_path / "dn.csv"
    short_csv = tmp_path / "short.csv"
    _write_trend_csv(up_csv, direction="up")
    _write_trend_csv(dn_csv, direction="down")
    _write_trend_csv(short_csv, direction="up", count=15)

    # Quantitative BUY + insufficient visual evidence (unreadable & empty)
    _assert_cleared_no_trade(
        analyze_combined(
            up_csv, {"unreadable_labels": True}, symbol="BTCUSDT", account_equity=10000.0
        ),
        expected_quant_dir="BUY",
    )
    _assert_cleared_no_trade(
        analyze_combined(up_csv, {}, symbol="BTCUSDT", account_equity=10000.0),
        expected_quant_dir="BUY",
    )

    # Quantitative SELL + insufficient visual evidence
    _assert_cleared_no_trade(
        analyze_combined(
            dn_csv, {"unreadable_labels": True}, symbol="BTCUSDT", account_equity=10000.0
        ),
        expected_quant_dir="SELL",
    )

    # Missing visual observations (None) & Invalid visual observations (string)
    _assert_cleared_no_trade(
        analyze_combined(up_csv, None, symbol="BTCUSDT", account_equity=10000.0),
        expected_quant_dir="BUY",
    )
    _assert_cleared_no_trade(
        analyze_combined(up_csv, "invalid-visual", symbol="BTCUSDT", account_equity=10000.0),
        expected_quant_dir="BUY",
    )

    # NO_TRADE from visual + BUY from quant
    _assert_cleared_no_trade(
        analyze_combined(
            up_csv, {"direction": "NO_TRADE"}, symbol="BTCUSDT", account_equity=10000.0
        ),
        expected_quant_dir="BUY",
    )

    # NO_TRADE from quant + BUY from visual
    _assert_cleared_no_trade(
        analyze_combined(short_csv, {"direction": "BUY"}, symbol="BTCUSDT", account_equity=10000.0),
        expected_quant_dir=None,
    )

    # Screenshot-only mode unchanged
    assert select_analysis_mode(has_screenshot=True, has_ohlcv=False) == "visual_analysis"
