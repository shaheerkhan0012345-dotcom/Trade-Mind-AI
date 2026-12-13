"""Tests for TTLCache, MarketNewsAPI, FRED, IntegrationManager, and MCP tools."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from trademind.core.config import Settings
from trademind.core.exceptions import ConfigurationError, TradeMindError
from trademind.core.interfaces import CalendarProvider, NewsProvider
from trademind.intelligence.cache import TTLCache
from trademind.intelligence.calendar import FREDAdapter
from trademind.intelligence.integrations import IntegrationManager
from trademind.intelligence.market_data import (
    BinanceAdapter,
    CoinGeckoAdapter,
    DataFreshness,
    FinnhubAdapter,
)
from trademind.intelligence.news import MarketNewsAPIAdapter
from trademind.mcp import TradeMindMCPTools


@pytest.mark.unit
def test_ttl_cache_and_cached_quote_freshness(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 1000.0}
    monkeypatch.setattr("trademind.intelligence.cache.time.monotonic", lambda: clock["now"])

    cache: TTLCache[str] = TTLCache(default_ttl_seconds=10.0)
    cache.set("k1", "v1")
    assert cache.get("k1") is not None
    assert cache.size() == 1
    clock["now"] += 11.0
    assert cache.get("k1") is None
    assert cache.size() == 0

    now_ms = int(datetime.now(tz=UTC).timestamp() * 1000)

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "symbol": "BTCUSDT",
                "lastPrice": "95000.0",
                "bidPrice": "94999.0",
                "askPrice": "95001.0",
                "quoteVolume": "1000000",
                "priceChangePercent": "1.0",
                "closeTime": now_ms,
            },
        )

    adapter = BinanceAdapter(transport=httpx.MockTransport(handler))
    mgr = IntegrationManager(Settings(_env_file=None), cache_ttl_seconds=30.0)

    first = mgr.get_cached_or_fetch_quote(adapter, "BTCUSDT")
    assert first.attribution.freshness == DataFreshness.REAL_TIME

    second = mgr.get_cached_or_fetch_quote(adapter, "BTCUSDT")
    assert second.attribution.freshness == DataFreshness.CACHED
    assert second.attribution.is_delayed is True
    adapter.close()


@pytest.mark.unit
def test_marketnewsapi_and_fred_adapters() -> None:
    def mnews_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params.get("token") == "mn-key"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "news_url": "https://example.com/tsla",
                        "title": "Tesla expands battery production",
                        "text": "New factory capacity announced.",
                        "source_name": "Reuters",
                        "date": "Sun, 13 Dec 2026 18:00:00 GMT",
                        "tickers": ["TSLA"],
                    }
                ]
            },
        )

    def fred_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params.get("api_key") == "a" * 32
        return httpx.Response(
            200,
            json={
                "observations": [
                    {"date": "2026-12-01", "value": "4.50"},
                    {"date": "2026-11-01", "value": "4.75"},
                ]
            },
        )

    mn = MarketNewsAPIAdapter(api_key="mn-key", transport=httpx.MockTransport(mnews_handler))
    assert isinstance(mn, NewsProvider)
    items = mn.fetch_news(symbols=["TSLA"], limit=5)
    assert len(items) == 1
    assert items[0].symbols == ["TSLA"]

    fred = FREDAdapter(api_key="a" * 32, transport=httpx.MockTransport(fred_handler))
    assert isinstance(fred, CalendarProvider)
    details = fred.fetch_series("FEDFUNDS", limit=2)
    assert details[0].actual == "4.50"
    assert details[0].previous == "4.75"

    mn.close()
    fred.close()


@pytest.mark.unit
def test_integration_manager_and_all_8_mcp_tools() -> None:
    settings = Settings(
        _env_file=None,
        market_data={"provider": "binance"},
        news={"provider": "official_rss"},
        calendar={"provider": "fred", "api_key": SecretStr("b" * 32)},
    )
    mgr = IntegrationManager(settings)
    assert mgr.build_market_data_adapter().provider_name == "binance"
    assert mgr.build_news_adapter().provider_name == "official_rss"
    assert mgr.build_calendar_adapter().provider_name == "fred"

    with pytest.raises(ConfigurationError):
        mgr.build_market_data_adapter("none")

    # Wire mock adapters for all 8 MCP tools
    now = datetime.now(tz=UTC)
    now_ms = int(now.timestamp() * 1000)

    def binance_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v3/ping":
            return httpx.Response(200, json={})
        if req.url.path == "/api/v3/ticker/24hr":
            return httpx.Response(
                200,
                json={
                    "symbol": "BTCUSDT",
                    "lastPrice": "95000.0",
                    "bidPrice": "94999.0",
                    "askPrice": "95001.0",
                    "quoteVolume": "1000000",
                    "priceChangePercent": "1.0",
                    "closeTime": now_ms,
                },
            )
        if req.url.path == "/api/v3/klines":
            rows = [
                [
                    int((now - timedelta(hours=35 - i)).timestamp() * 1000),
                    str(94000 + i * 20),
                    str(94100 + i * 20),
                    str(93950 + i * 20),
                    str(94050 + i * 20),
                    "100.0",
                ]
                for i in range(30)
            ]
            return httpx.Response(200, json=rows)
        return httpx.Response(404)

    def cg_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": {"market_cap_percentage": {"btc": 55.0}}})

    def fh_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/stock/profile2":
            return httpx.Response(200, json={"name": "Apple Inc", "exchange": "NASDAQ"})
        if req.url.path == "/api/v1/stock/metric":
            return httpx.Response(200, json={"metric": {"peTTM": 30.0}})
        return httpx.Response(404)

    def fred_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"observations": [{"date": "2026-12-01", "value": "4.50"}]})

    def mn_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "news_url": "https://example.com/1",
                        "title": "Market steady",
                        "source_name": "Reuters",
                        "date": now.isoformat(),
                    }
                ]
            },
        )

    b_adapter = BinanceAdapter(transport=httpx.MockTransport(binance_handler))
    cg_adapter = CoinGeckoAdapter(transport=httpx.MockTransport(cg_handler))
    mn_adapter = MarketNewsAPIAdapter(api_key="mn", transport=httpx.MockTransport(mn_handler))
    fred_adapter = FREDAdapter(api_key="c" * 32, transport=httpx.MockTransport(fred_handler))
    fh_adapter = FinnhubAdapter(api_key="fh", transport=httpx.MockTransport(fh_handler))

    tools = TradeMindMCPTools(
        market_adapter=b_adapter,
        news_adapter=mn_adapter,
        calendar_adapter=fred_adapter,
        coingecko_adapter=cg_adapter,
    )
    assert tools.get_market_price("BTCUSDT")["last_price"] == 95000.0
    assert len(tools.get_historical_candles("BTCUSDT", "1h", 30)) == 30
    assert tools.get_market_overview()["crypto_dominance_pct"]["BTC"] == 55.0
    assert len(tools.search_financial_news(["AAPL"])) == 1
    assert "events" in tools.get_economic_calendar(7)
    assert "rsi_14" in tools.calculate_indicators("BTCUSDT", "1h", 30)["values"]
    assert tools.analyze_market("BTCUSDT", "1h", 30)["symbol"] == "BTCUSDT"

    fh_tools = TradeMindMCPTools(market_adapter=fh_adapter)
    assert fh_tools.get_asset_information("AAPL")["company_name"] == "Apple Inc"

    with pytest.raises(TradeMindError, match="Invalid timeframe"):
        tools.get_historical_candles("BTCUSDT", "invalid", 10)

    b_adapter.close()
    cg_adapter.close()
    mn_adapter.close()
    fred_adapter.close()
    fh_adapter.close()
