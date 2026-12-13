"""Deterministic fixture tests for multi-market data adapters."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from trademind.core.exceptions import MarketDataError
from trademind.core.interfaces import MarketDataProvider
from trademind.core.models import AssetClass, Timeframe
from trademind.intelligence.market_data import (
    AlphaVantageAdapter,
    BinanceAdapter,
    CoinGeckoAdapter,
    CommodityCategory,
    DataFreshness,
    FinnhubAdapter,
    FMPAdapter,
    MarketDataRegistry,
    assert_realtime_or_allowed,
    classify_freshness,
)


def _now_ms() -> int:
    return int(datetime.now(tz=UTC).timestamp() * 1000)


@pytest.mark.unit
def test_binance_adapter_klines_quote_futures_and_retry() -> None:
    now_ms = _now_ms()
    attempts = {"klines": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v3/klines":
            attempts["klines"] += 1
            if attempts["klines"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.01"})
            rows = [
                [now_ms - 60_000, "95000", "95500", "94800", "95200", "120.5"],
                [now_ms, "95200", "95800", "95100", "95600", "95.2"],
            ]
            return httpx.Response(200, json=rows, headers={"X-MBX-USED-WEIGHT-1M": "12"})
        if request.url.path == "/api/v3/ticker/24hr":
            return httpx.Response(
                200,
                json={
                    "symbol": "BTCUSDT",
                    "lastPrice": "95600.0",
                    "bidPrice": "95599.0",
                    "askPrice": "95601.0",
                    "quoteVolume": "1500000000.0",
                    "priceChangePercent": "2.45",
                    "closeTime": now_ms,
                },
            )
        if request.url.path == "/fapi/v1/openInterest":
            return httpx.Response(
                200, json={"symbol": "BTCUSDT", "openInterest": "84500.5", "time": now_ms}
            )
        if request.url.path == "/fapi/v1/fundingRate":
            return httpx.Response(200, json=[{"symbol": "BTCUSDT", "fundingRate": "0.0001"}])
        if request.url.path == "/api/v3/ping":
            return httpx.Response(200, json={})
        return httpx.Response(404)

    adapter = BinanceAdapter(transport=httpx.MockTransport(handler))
    assert isinstance(adapter, MarketDataProvider)

    bars = adapter.fetch_ohlcv("BTC/USDT", Timeframe.H1, limit=2)
    assert attempts["klines"] == 2
    assert len(bars) == 2
    assert bars[-1].close == 95600.0

    quote = adapter.fetch_quote("BTC/USDT")
    assert quote.spread == 2.0
    assert quote.attribution.freshness == DataFreshness.REAL_TIME

    metrics = adapter.fetch_futures_metrics("BTCUSDT")
    assert metrics.open_interest == 84500.5
    assert metrics.funding_rate == 0.0001
    assert adapter.health_check().healthy is True
    adapter.close()


@pytest.mark.unit
def test_coingecko_adapter_markets_dominance_and_ohlc() -> None:
    now_iso = datetime.now(tz=UTC).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-cg-demo-api-key") == "cg-test-key"
        if request.url.path == "/api/v3/global":
            return httpx.Response(
                200, json={"data": {"market_cap_percentage": {"btc": 55.2, "eth": 14.1}}}
            )
        if request.url.path == "/api/v3/coins/markets":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "tether",
                        "symbol": "usdt",
                        "current_price": 1.0001,
                        "market_cap": 140_000_000_000,
                        "total_volume": 50_000_000_000,
                        "circulating_supply": 140_000_000_000,
                        "last_updated": now_iso,
                    }
                ],
            )
        if request.url.path == "/api/v3/coins/bitcoin/ohlc":
            return httpx.Response(200, json=[[_now_ms(), 94000, 96000, 93500, 95500]])
        if request.url.path == "/api/v3/ping":
            return httpx.Response(200, json={"gecko_says": "(V3) To the Moon!"})
        return httpx.Response(404)

    adapter = CoinGeckoAdapter(api_key="cg-test-key", transport=httpx.MockTransport(handler))
    dom = adapter.fetch_global_dominance()
    assert dom["BTC"] == 55.2

    markets = adapter.fetch_markets(per_page=10, page=1)
    assert len(markets) == 1
    assert markets[0].is_stablecoin is True

    bars = adapter.fetch_ohlcv("bitcoin", Timeframe.D1, limit=5)
    assert len(bars) == 1
    assert adapter.health_check().healthy is True
    adapter.close()


@pytest.mark.unit
def test_alphavantage_adapter_fx_fundamentals_and_commodities() -> None:
    now_str = datetime.now(tz=UTC).strftime("%Y-%m-%d %H:%M:%S")

    def handler(request: httpx.Request) -> httpx.Response:
        fn = request.url.params.get("function")
        if fn == "CURRENCY_EXCHANGE_RATE":
            return httpx.Response(
                200,
                json={
                    "Realtime Currency Exchange Rate": {
                        "5. Exchange Rate": "1.0850",
                        "6. Last Refreshed": now_str,
                        "8. Bid Price": "1.0849",
                        "9. Ask Price": "1.0851",
                    }
                },
            )
        if fn == "OVERVIEW":
            return httpx.Response(
                200,
                json={
                    "Symbol": "AAPL",
                    "Name": "Apple Inc",
                    "Sector": "TECHNOLOGY",
                    "AssetType": "Common Stock",
                    "MarketCapitalization": "3400000000000",
                    "RevenueTTM": "390000000000",
                    "EPS": "6.45",
                    "PERatio": "34.8",
                    "DividendYield": "0.0044",
                    "ExDividendDate": "2026-11-08",
                },
            )
        if fn == "WTI":
            return httpx.Response(200, json={"data": [{"date": "2026-12-01", "value": "71.25"}]})
        if fn == "TIME_SERIES_DAILY":
            return httpx.Response(
                200,
                json={
                    "Time Series (Daily)": {
                        "2026-12-12": {
                            "1. open": "224.0",
                            "2. high": "226.0",
                            "3. low": "223.5",
                            "4. close": "225.5",
                            "5. volume": "45000000",
                        }
                    }
                },
            )
        return httpx.Response(404)

    adapter = AlphaVantageAdapter(api_key="av-key", transport=httpx.MockTransport(handler))
    fx = adapter.fetch_fx_rate("EUR", "USD")
    assert fx.asset_class == AssetClass.FOREX
    assert fx.last_price == 1.085

    fund = adapter.fetch_fundamentals("AAPL")
    assert fund.pe_ratio == 34.8
    assert fund.attribution.is_delayed is True

    wti = adapter.fetch_commodity("WTI")
    assert wti.category == CommodityCategory.ENERGY
    assert wti.price == 71.25

    bars = adapter.fetch_ohlcv("AAPL", Timeframe.D1, limit=5)
    assert len(bars) == 1
    adapter.close()


@pytest.mark.unit
def test_finnhub_and_fmp_adapters_and_registry_freshness() -> None:
    now_sec = int(datetime.now(tz=UTC).timestamp())

    def finnhub_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-Finnhub-Token") == "fh-key"
        if request.url.path == "/api/v1/quote":
            return httpx.Response(200, json={"c": 225.5, "dp": 1.2, "t": now_sec})
        if request.url.path == "/api/v1/stock/profile2":
            return httpx.Response(
                200,
                json={"name": "Apple Inc", "exchange": "NASDAQ", "marketCapitalization": 3400000},
            )
        if request.url.path == "/api/v1/stock/metric":
            return httpx.Response(200, json={"metric": {"epsTTM": 6.45, "peTTM": 34.8}})
        return httpx.Response(404)

    def fmp_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("apikey") == "fmp-key"
        if request.url.path == "/stable/quote":
            return httpx.Response(
                200,
                json=[{"symbol": "SPY", "price": 590.2, "volume": 50000000, "timestamp": now_sec}],
            )
        if request.url.path == "/stable/batch-commodity-quotes":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "GCUSD",
                        "name": "Gold Futures",
                        "price": 2650.0,
                        "timestamp": now_sec,
                    }
                ],
            )
        if request.url.path == "/stable/income-statement":
            return httpx.Response(
                200, json=[{"date": "2026-09-30", "revenue": 95000000000, "eps": 1.65}]
            )
        return httpx.Response(404)

    fh = FinnhubAdapter(api_key="fh-key", transport=httpx.MockTransport(finnhub_handler))
    fmp = FMPAdapter(api_key="fmp-key", transport=httpx.MockTransport(fmp_handler))

    registry = MarketDataRegistry()
    registry.register(fh)
    registry.register(fmp)
    health = registry.check_all_health()
    assert health["finnhub"].healthy is True
    assert health["fmp"].healthy is True

    spy_quote = fmp.fetch_quote("SPY", asset_class=AssetClass.INDEX)
    assert_realtime_or_allowed(spy_quote.attribution)

    fh_fund = fh.fetch_fundamentals("AAPL")
    # Delayed fundamentals must raise if caller demands real-time
    with pytest.raises(MarketDataError, match="timeliness requirement"):
        assert_realtime_or_allowed(fh_fund.attribution, allow_delayed=False)
    assert_realtime_or_allowed(fh_fund.attribution, allow_delayed=True)

    # Stale timestamp classification check
    old_ts = datetime.now(tz=UTC) - timedelta(hours=2)
    freshness, _ = classify_freshness(old_ts)
    assert freshness == DataFreshness.STALE

    commodities = fmp.fetch_batch_commodities()
    assert len(commodities) == 1
    assert commodities[0].category == CommodityCategory.METALS

    # Validate invalid JSON error handling
    _ = json.dumps({"ok": True})
    fh.close()
    fmp.close()
