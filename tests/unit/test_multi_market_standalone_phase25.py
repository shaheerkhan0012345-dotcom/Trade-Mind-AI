"""Phase 25 multi-market standalone tests across Crypto, Forex, Stocks, Indices, Commodities."""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from scripts.standalone_analyze import (
    analyze_file,
    normalize_market_name,
    suggest_market_from_symbol,
)


def _make_market_bars(
    count: int = 80,
    *,
    start_price: float = 100.0,
    step: float = 0.8,
    skip_weekends: bool = False,
    include_volume: bool = True,
) -> list[dict[str, object]]:
    ts = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)  # Monday
    rows: list[dict[str, object]] = []
    price = start_price
    i = 0
    while len(rows) < count:
        if skip_weekends and ts.weekday() in {5, 6}:
            ts += timedelta(hours=1)
            continue
        wiggle = step * 0.3 if i % 4 == 0 else 0.0
        o = price
        c = max(0.0001, price + step - wiggle)
        h = max(o, c) + abs(step) * 0.75
        low_p = min(o, c) - abs(step) * 0.6
        rows.append(
            {
                "timestamp": ts.isoformat(),
                "open": round(o, 5),
                "high": round(h, 5),
                "low": round(low_p, 5),
                "close": round(c, 5),
                "volume": (1500.0 + i * 15.0) if include_volume else 0.0,
            }
        )
        price = c
        ts += timedelta(hours=1)
        i += 1
    return rows


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.unit
def test_symbol_suggestion_and_ambiguity_handling() -> None:
    assert normalize_market_name("stocks") == "equity"
    assert normalize_market_name("indices") == "index"
    assert normalize_market_name("commodities") == "commodity"

    btc = suggest_market_from_symbol("BTCUSDT")
    assert btc["suggested_market"] == "crypto" and btc["ambiguous"] is False

    eur = suggest_market_from_symbol("EURUSD")
    assert eur["suggested_market"] == "forex" and eur["ambiguous"] is False

    spx = suggest_market_from_symbol("SPX500")
    assert spx["suggested_market"] == "index" and spx["ambiguous"] is True

    xau = suggest_market_from_symbol("XAUUSD")
    assert xau["suggested_market"] == "commodity" and xau["ambiguous"] is True

    aapl = suggest_market_from_symbol("AAPL")
    assert aapl["suggested_market"] == "equity"


@pytest.mark.unit
def test_five_markets_parsing_sessions_precision_and_risk_metadata(tmp_path: Path) -> None:
    # 1. Crypto (BTCUSDT, 24/7, base units)
    btc_csv = tmp_path / "BTCUSDT.csv"
    _write_csv(btc_csv, _make_market_bars(80, start_price=50000.0, step=150.0))
    res_btc = analyze_file(
        btc_csv,
        symbol="BTCUSDT",
        asset_class="auto",
        timeframe="1h",
        account_equity=10000.0,
        instrument_meta={"price_precision": 2},
    )
    assert res_btc["data_quality"]["valid"] is True
    assert res_btc["signal"]["direction"] == "BUY"
    assert res_btc["risk_analysis"]["position_size_unit_label"] == "base_units"
    assert res_btc["risk_analysis"]["position_size_units"] > 0

    # 2. Forex (EURUSD, weekend closure expected, pip/pipette & lots with vs without pip_value)
    fx_csv = tmp_path / "EURUSD.csv"
    _write_csv(
        fx_csv,
        _make_market_bars(
            80, start_price=1.0800, step=0.0012, skip_weekends=True, include_volume=False
        ),
    )
    res_fx_no_meta = analyze_file(
        fx_csv,
        symbol="EURUSD",
        asset_class="forex",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_fx_no_meta["data_quality"]["valid"] is True
    assert res_fx_no_meta["risk_analysis"]["stop_distance_pips"] > 0
    assert res_fx_no_meta["risk_analysis"]["position_size_units"] is None
    assert "pip_value_per_lot" in res_fx_no_meta["risk_analysis"]["missing_metadata"]

    res_fx_with_meta = analyze_file(
        fx_csv,
        symbol="EURUSD",
        asset_class="forex",
        timeframe="1h",
        account_equity=10000.0,
        instrument_meta={"pip_value_per_lot": 10.0, "price_precision": 5},
    )
    assert res_fx_with_meta["risk_analysis"]["position_size_unit_label"] == "lots"
    assert res_fx_with_meta["risk_analysis"]["position_size_units"] > 0

    # 3. Stocks (AAPL, weekend gaps expected, shares)
    aapl_csv = tmp_path / "AAPL.csv"
    _write_csv(aapl_csv, _make_market_bars(80, start_price=180.0, step=1.1, skip_weekends=True))
    res_aapl = analyze_file(
        aapl_csv,
        symbol="AAPL",
        asset_class="stocks",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_aapl["market_information"]["market"] == "equity"
    assert res_aapl["data_quality"]["expected_session_gaps"] >= 0
    assert res_aapl["risk_analysis"]["position_size_unit_label"] == "shares"
    assert res_aapl["risk_analysis"]["position_size_units"] > 0

    # 4. Indices (SPX500, ambiguous auto rejected, contracts only with multiplier)
    spx_csv = tmp_path / "SPX500.csv"
    _write_csv(
        spx_csv,
        _make_market_bars(
            80, start_price=5000.0, step=12.0, skip_weekends=True, include_volume=False
        ),
    )
    with pytest.raises(ValueError, match="ambiguous"):
        analyze_file(spx_csv, symbol="SPX500", asset_class="auto", timeframe="1h")

    res_spx_no_mult = analyze_file(
        spx_csv,
        symbol="SPX500",
        asset_class="indices",
        timeframe="1h",
        account_equity=10000.0,
    )
    assert res_spx_no_mult["risk_analysis"]["position_size_units"] is None
    assert "contract_multiplier" in res_spx_no_mult["risk_analysis"]["missing_metadata"]

    res_spx_mult = analyze_file(
        spx_csv,
        symbol="SPX500",
        asset_class="index",
        timeframe="1h",
        account_equity=10000.0,
        instrument_meta={"contract_multiplier": 50.0, "price_precision": 2},
    )
    assert res_spx_mult["risk_analysis"]["position_size_unit_label"] == "contracts"
    assert res_spx_mult["risk_analysis"]["position_size_units"] > 0

    # 5. Commodities (XAUUSD, spot/futures/CFD distinction, contracts only with multiplier)
    xau_csv = tmp_path / "XAUUSD.csv"
    _write_csv(xau_csv, _make_market_bars(80, start_price=2400.0, step=6.0, skip_weekends=True))
    res_xau = analyze_file(
        xau_csv,
        symbol="XAUUSD",
        asset_class="commodities",
        timeframe="1h",
        account_equity=10000.0,
        instrument_meta={
            "contract_multiplier": 100.0,
            "instrument_kind": "gold_futures",
            "price_precision": 2,
        },
    )
    assert res_xau["market_information"]["market"] == "commodity"
    assert res_xau["signal"]["direction"] == "BUY"
    assert res_xau["risk_analysis"]["position_size_unit_label"] == "contracts"
    assert res_xau["risk_analysis"]["position_size_units"] > 0
