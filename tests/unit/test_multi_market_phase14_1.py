"""Deterministic fixture tests for Phase 14.1 Multi-Market Operational Readiness.

NOTE: All market data fixtures in this file are deterministic test fixtures.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from trademind.cli import main as cli_main
from trademind.core.config import Settings
from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data import (
    AlphaVantageAdapter,
    DataQualityTier,
    MarketDataNormalizer,
    assert_provider_supports,
    detect_market_session,
    evaluate_market_readiness,
    get_market_profile,
    is_expected_market_gap,
    resolve_conversational_request,
)
from trademind.intelligence.strategy.pipeline import CentralIntelligenceEngine
from trademind.intelligence.strategy.schemas import AnalysisRequest


@pytest.mark.unit
def test_conversational_request_parsing_for_all_five_markets() -> None:
    r_crypto = resolve_conversational_request("Analyze BTCUSDT on the 1-hour timeframe.")
    assert r_crypto.symbol == "BTCUSDT"
    assert r_crypto.asset_class == AssetClass.CRYPTO
    assert r_crypto.timeframe == Timeframe.H1
    assert r_crypto.provider_symbols["binance"] == "BTCUSDT"

    r_fx = resolve_conversational_request("Analyze EURUSD on the 4-hour timeframe.")
    assert r_fx.symbol == "EUR/USD"
    assert r_fx.asset_class == AssetClass.FOREX
    assert r_fx.timeframe == Timeframe.H4
    assert r_fx.provider_symbols["finnhub"] == "OANDA:EUR_USD"

    r_eq = resolve_conversational_request("Analyze AAPL on the daily timeframe.")
    assert r_eq.symbol == "AAPL"
    assert r_eq.asset_class == AssetClass.EQUITY
    assert r_eq.timeframe == Timeframe.D1
    assert r_eq.provider_symbols["alphavantage"] == "AAPL"

    r_idx = resolve_conversational_request("Analyze the S&P 500.")
    assert r_idx.symbol == "SPX"
    assert r_idx.asset_class == AssetClass.INDEX
    assert r_idx.timeframe == Timeframe.D1
    assert r_idx.provider_symbols["fmp"] == "^GSPC"
    assert "non-tradable" in r_idx.instrument_note.lower()

    r_cmd = resolve_conversational_request("Analyze gold.")
    assert r_cmd.symbol == "GC"
    assert r_cmd.asset_class == AssetClass.COMMODITY
    assert r_cmd.timeframe == Timeframe.D1
    assert r_cmd.provider_symbols["fmp"] == "GCUSD"
    assert r_cmd.provider_symbols["alphavantage"] == "GOLD"

    with pytest.raises(MarketDataError, match="Could not identify"):
        resolve_conversational_request("Analyze the market please")

    with pytest.raises(MarketDataError):
        resolve_conversational_request("Analyze XYZ123UNKNOWN")


@pytest.mark.unit
def test_readiness_separation_and_timeframe_compatibility() -> None:
    cfg = Settings(_env_file=None)
    r_crypto = resolve_conversational_request("Analyze BTCUSDT on the 1-hour timeframe.")
    st_crypto = evaluate_market_readiness(r_crypto, settings=cfg)
    assert st_crypto.provider_configured is True
    assert st_crypto.market_and_timeframe_supported is True
    assert st_crypto.data_retrieved is False  # not claimed retrieved without real fetch

    r_fx = resolve_conversational_request("Analyze EURUSD on the 4-hour timeframe.")
    st_fx = evaluate_market_readiness(r_fx, settings=cfg)
    assert st_fx.provider_configured is False
    assert any("No API key configured" in lim for lim in st_fx.limitations)

    # Alpha Vantage does not support 1h
    with pytest.raises(MarketDataError, match="does not support timeframe"):
        assert_provider_supports("alphavantage", AssetClass.EQUITY, Timeframe.H1)

    assert cli_main(["analyze", "--query", "Analyze gold.", "--offline"]) == 0


@pytest.mark.unit
def test_market_profiles_sessions_and_weekend_gap_handling() -> None:
    assert get_market_profile(AssetClass.CRYPTO).has_weekend_closure is False
    assert get_market_profile(AssetClass.FOREX).has_weekend_closure is True

    sat = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
    assert detect_market_session(AssetClass.CRYPTO, sat) == "crypto_24_7"
    assert detect_market_session(AssetClass.FOREX, sat) == "weekend_closed"

    fri_close = datetime(2026, 12, 11, 21, 0, tzinfo=UTC)
    sun_open = datetime(2026, 12, 13, 22, 0, tzinfo=UTC)
    assert is_expected_market_gap(AssetClass.FOREX, fri_close, sun_open) is True
    assert is_expected_market_gap(AssetClass.CRYPTO, fri_close, sun_open) is False

    # Normalizer does not penalize normal Forex weekend gap on 1h bars
    fx_bars = [
        OHLCVBar(
            symbol="EUR/USD",
            timeframe=Timeframe.H1,
            timestamp=fri_close,
            open=1.08,
            high=1.082,
            low=1.079,
            close=1.081,
            volume=100.0,
        ),
        OHLCVBar(
            symbol="EUR/USD",
            timeframe=Timeframe.H1,
            timestamp=sun_open,
            open=1.081,
            high=1.083,
            low=1.08,
            close=1.082,
            volume=100.0,
        ),
    ]
    norm_fx = MarketDataNormalizer().normalize(
        fx_bars,
        asset_class=AssetClass.FOREX,
        provider="finnhub",
        now=sun_open + timedelta(minutes=65),
    )
    assert not any("unexpected timeframe gap" in i for i in norm_fx.issues)

    # Same gap on Crypto 24/7 IS flagged as unexpected gap
    norm_cry = MarketDataNormalizer().normalize(
        fx_bars,
        asset_class=AssetClass.CRYPTO,
        provider="binance",
        now=sun_open + timedelta(minutes=65),
    )
    assert any("unexpected timeframe gap" in i for i in norm_cry.issues)

    # Stale and missing data checks
    stale = MarketDataNormalizer().normalize(
        fx_bars,
        asset_class=AssetClass.FOREX,
        provider="finnhub",
        now=sun_open + timedelta(hours=10),
        max_age_seconds=3600,
    )
    assert stale.quality_tier == DataQualityTier.STALE
    missing = MarketDataNormalizer().normalize(
        [], asset_class=AssetClass.CRYPTO, provider="binance"
    )
    assert missing.quality_tier == DataQualityTier.MISSING


@pytest.mark.unit
def test_strategy_compatibility_and_provider_failure() -> None:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    bars = [
        OHLCVBar(
            symbol="EUR/USD",
            timeframe=Timeframe.H4,
            timestamp=now - timedelta(hours=4 * (45 - i)),
            open=1.08,
            high=1.085,
            low=1.078,
            close=1.082 + (i % 3) * 0.001,
            volume=0.0,
        )
        for i in range(45)
    ]
    req = AnalysisRequest(
        symbol="EUR/USD",
        market=AssetClass.FOREX,
        timeframe=Timeframe.H4,
        analysis_date=now,
    )
    dec = CentralIntelligenceEngine().run(req, ltf_bars=bars)
    mom = next(e for e in dec.strategy_evaluations if e.strategy.name == "momentum_continuation")
    vb = next(e for e in dec.strategy_evaluations if e.strategy.name == "volatility_breakout")
    assert mom.eligible is False
    assert any("not supported for 'forex' market" in f for f in mom.failed_conditions)
    assert vb.eligible is False
    assert any("requires reliable volume" in f for f in vb.failed_conditions)

    # Provider failure on HTTP 500
    av = AlphaVantageAdapter(
        api_key="test-key",
        max_retries=0,
        transport=httpx.MockTransport(lambda req: httpx.Response(500, text="Server error")),
    )
    with pytest.raises(MarketDataError):
        av.fetch_ohlcv("AAPL", Timeframe.D1)
