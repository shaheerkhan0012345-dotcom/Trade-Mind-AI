"""Comprehensive tests for Phase 13.1 Market-Data Infrastructure."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from trademind.cli import run_doctor
from trademind.core.config import Settings
from trademind.core.exceptions import MarketDataError
from trademind.core.models import AssetClass, OHLCVBar, Timeframe
from trademind.intelligence.market_data import (
    BinanceAdapter,
    DataQualityTier,
    FallbackMarketDataClient,
    MarketDataNormalizer,
    map_symbol_for_provider,
)


@pytest.mark.unit
def test_symbol_mapper_across_asset_classes() -> None:
    assert (
        map_symbol_for_provider("BTC/USDT", asset_class=AssetClass.CRYPTO, provider="binance")
        == "BTCUSDT"
    )
    assert (
        map_symbol_for_provider("BTCUSDT", asset_class=AssetClass.CRYPTO, provider="coingecko")
        == "bitcoin"
    )
    assert (
        map_symbol_for_provider("EUR/USD", asset_class=AssetClass.FOREX, provider="finnhub")
        == "OANDA:EUR_USD"
    )
    assert (
        map_symbol_for_provider("GC", asset_class=AssetClass.COMMODITY, provider="fmp") == "GCUSD"
    )
    assert (
        map_symbol_for_provider("CL", asset_class=AssetClass.COMMODITY, provider="alphavantage")
        == "WTI"
    )
    assert map_symbol_for_provider("SPX", asset_class=AssetClass.INDEX, provider="fmp") == "^GSPC"

    with pytest.raises(MarketDataError, match="Ambiguous crypto symbol"):
        map_symbol_for_provider("BTC", asset_class=AssetClass.CRYPTO, provider="binance")

    with pytest.raises(MarketDataError, match="Unsupported"):
        map_symbol_for_provider("UNKNOWNCOIN", asset_class=AssetClass.CRYPTO, provider="coingecko")


@pytest.mark.unit
def test_normalizer_gaps_outliers_and_incomplete_candles() -> None:
    now = datetime(2026, 12, 13, 12, 30, tzinfo=UTC)
    bars = [
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=datetime(2026, 12, 13, 8, 0, tzinfo=UTC),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=500.0,
        ),
        # 2-hour gap (missing 09:00 bar) + >25% outlier jump
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=datetime(2026, 12, 13, 10, 0, tzinfo=UTC),
            open=130.0,
            high=135.0,
            low=129.0,
            close=132.0,
            volume=800.0,
        ),
        # Forming 12:00-13:00 bar (closes at 13:00 > now=12:30)
        OHLCVBar(
            symbol="BTCUSDT",
            timeframe=Timeframe.H1,
            timestamp=datetime(2026, 12, 13, 12, 0, tzinfo=UTC),
            open=132.0,
            high=133.0,
            low=131.0,
            close=132.5,
            volume=100.0,
        ),
    ]

    res = MarketDataNormalizer().normalize(
        bars,
        asset_class=AssetClass.CRYPTO,
        provider="binance",
        currency="USDT",
        now=now,
        max_age_seconds=10_000,
    )
    assert res.incomplete_excluded == 1
    assert res.gap_count == 1
    assert res.outlier_count == 1
    assert res.quality_tier == DataQualityTier.FRESH_PARTIAL
    assert len(res.candles) == 2
    assert res.candles[-1].close_timestamp == datetime(2026, 12, 13, 11, 0, tzinfo=UTC)
    assert res.candles[-1].currency == "USDT"
    assert res.candles[-1].is_completed is True


@pytest.mark.unit
def test_binance_pagination_start_end_and_exclude_forming() -> None:
    now = datetime.now(tz=UTC)
    base_ms = int((now - timedelta(hours=1205)).timestamp() * 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v3/klines":
            limit = int(req.url.params.get("limit", "1000"))
            end_ms = req.url.params.get("endTime")
            start_idx = 0 if end_ms is not None else 200
            rows = []
            for i in range(limit):
                open_ms = base_ms + (start_idx + i) * 3_600_000
                close_ms = open_ms + 3_599_999
                rows.append([open_ms, "100.0", "101.0", "99.0", "100.5", "50.0", close_ms])
            return httpx.Response(200, json=rows)
        return httpx.Response(404)

    adapter = BinanceAdapter(transport=httpx.MockTransport(handler))
    bars = adapter.fetch_ohlcv(
        "BTCUSDT",
        Timeframe.H1,
        limit=1200,
        start_time=now - timedelta(hours=1300),
        end_time=now,
        exclude_forming=True,
    )
    assert len(bars) == 1200
    adapter.close()


@pytest.mark.unit
def test_fallback_client_attribution_cache_and_doctor_caps() -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)

    class _FailingProvider:
        provider_name = "binance"

        def fetch_ohlcv(
            self, symbol: str, timeframe: Timeframe, limit: int = 100
        ) -> list[OHLCVBar]:
            raise MarketDataError("Simulated Binance outage")

    class _BackupProvider:
        provider_name = "coingecko"

        def fetch_ohlcv(
            self, symbol: str, timeframe: Timeframe, limit: int = 100
        ) -> list[OHLCVBar]:
            assert symbol == "bitcoin"
            return [
                OHLCVBar(
                    symbol=symbol,
                    timeframe=timeframe,
                    timestamp=now,
                    open=95000,
                    high=95500,
                    low=94500,
                    close=95200,
                    volume=0.0,
                )
            ]

    client = FallbackMarketDataClient(
        [_FailingProvider(), _BackupProvider()], cache_ttl_seconds=60.0
    )
    res1 = client.fetch_ohlcv("BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1)
    assert res1.selected_provider == "coingecko"
    assert res1.mapped_symbol == "bitcoin"
    assert res1.fallback_used is True
    assert res1.attempted_providers == ["binance", "coingecko"]
    assert res1.from_cache is False

    res2 = client.fetch_ohlcv("BTCUSDT", asset_class=AssetClass.CRYPTO, timeframe=Timeframe.H1)
    assert res2.from_cache is True

    docs = run_doctor(Settings(_env_file=None), offline=True)
    av_doc = next(d for d in docs if d.provider == "alphavantage")
    assert "equity" in av_doc.capabilities
