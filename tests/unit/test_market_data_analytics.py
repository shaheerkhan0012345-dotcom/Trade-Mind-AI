"""Unit tests for multi-market analytics (Forex, Crypto, Commodities)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from trademind.core.exceptions import MarketDataError
from trademind.intelligence.market_data import (
    COMMODITY_SPECS,
    DataFreshness,
    ForexPairCategory,
    ProviderAttribution,
    build_forex_pair_metrics,
    calculate_annualized_funding_rate,
    calculate_correlation,
    calculate_lot_units,
    calculate_pip_size,
    calculate_pip_value_usd,
    classify_forex_pair,
    evaluate_stablecoin_peg,
    get_active_fx_sessions,
)


@pytest.mark.unit
def test_forex_classification_pips_lots_and_sessions() -> None:
    assert classify_forex_pair("EURUSD") == ForexPairCategory.MAJOR
    assert classify_forex_pair("EUR/GBP") == ForexPairCategory.MINOR
    assert classify_forex_pair("USD/MXN") == ForexPairCategory.EXOTIC

    assert calculate_pip_size("EUR/USD") == 0.0001
    assert calculate_pip_size("USD/JPY") == 0.01

    assert calculate_lot_units(1.0, lot_type="standard") == 100_000.0
    assert calculate_lot_units(2.0, lot_type="mini") == 20_000.0
    assert calculate_lot_units(5.0, lot_type="micro") == 5_000.0

    assert calculate_pip_value_usd("EUR/USD", 1.0850, lots=1.0) == 10.0
    jpy_pip_val = calculate_pip_value_usd("USD/JPY", 150.0, lots=1.0)
    assert jpy_pip_val == pytest.approx(6.6667, rel=1e-3)

    overlap_dt = datetime(2026, 12, 14, 14, 0, tzinfo=UTC)
    assert get_active_fx_sessions(overlap_dt) == ["London", "New York"]


@pytest.mark.unit
def test_forex_pair_metrics_and_correlation() -> None:
    now = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)
    attr = ProviderAttribution(
        provider="alphavantage",
        endpoint="CURRENCY_EXCHANGE_RATE",
        fetched_at=now,
        data_timestamp=now,
        freshness=DataFreshness.REAL_TIME,
    )
    metrics = build_forex_pair_metrics(
        "EUR/USD",
        1.0850,
        attr,
        bid=1.0849,
        ask=1.0851,
        central_bank_rate_diff_pct=-1.25,
    )
    assert metrics.spread_pips == 2.0
    assert metrics.pip_value_per_standard_lot_usd == 10.0
    assert "London" in metrics.active_sessions

    assert calculate_correlation([1.0, 2.0, 3.0], [2.0, 4.0, 6.0]) == 1.0
    assert calculate_correlation([1.0, 2.0, 3.0], [6.0, 4.0, 2.0]) == -1.0

    with pytest.raises(MarketDataError):
        calculate_correlation([1.0], [1.0])


@pytest.mark.unit
def test_crypto_funding_stablecoin_peg_and_commodities() -> None:
    # 0.01% per 8h (3x/day) = 10.95% annualized
    assert calculate_annualized_funding_rate(0.0001) == 10.95

    peg_ok = evaluate_stablecoin_peg(1.0005)
    assert peg_ok["within_peg"] is True

    peg_broken = evaluate_stablecoin_peg(0.97)
    assert peg_broken["within_peg"] is False

    for code in ("GC", "SI", "CL", "NG", "ZC", "ZW", "ZS"):
        assert code in COMMODITY_SPECS
