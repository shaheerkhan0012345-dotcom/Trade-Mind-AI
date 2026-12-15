"""Phase 15.3 tests for TradeMindToolInterface and MCP server integration."""

from __future__ import annotations

import json
import sys
import time
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from trademind.core.exceptions import ConfigurationError, MarketDataError
from trademind.core.models import (
    AssetClass,
    EventImpact,
    OHLCVBar,
    Timeframe,
)
from trademind.execution.paper.engine import PaperTradingEngine
from trademind.execution.tracking.tracker import SignalTracker
from trademind.intelligence.calendar.schemas import CalendarEventDetail
from trademind.intelligence.market_data.schemas import (
    DataFreshness,
    MarketQuote,
    ProviderAttribution,
    ProviderHealthStatus,
)
from trademind.intelligence.news.schemas import RawNewsArticle
from trademind.intelligence.signals.schemas import (
    ConfidenceAssessment,
    ConfidenceTier,
    StructuredTradeSignal,
)
from trademind.intelligence.strategy.schemas import TradeDecision, TradingStyle
from trademind.mcp import TradeMindToolInterface, create_mcp_server, run_mcp_server


def _make_bars(
    symbol: str = "BTCUSDT",
    count: int = 40,
    *,
    now: datetime | None = None,
    age_hours: float = 0.0,
) -> list[OHLCVBar]:
    ref = (now or datetime.now(tz=UTC)) - timedelta(hours=age_hours)
    bars: list[OHLCVBar] = []
    for i in range(count):
        ts = ref - timedelta(hours=count - i)
        base = 90000.0 + i * 25.0
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=Timeframe.H1,
                timestamp=ts,
                open=base,
                high=base + 50.0,
                low=base - 30.0,
                close=base + 20.0,
                volume=120.0 + i,
                provider="mock_binance",
            )
        )
    return bars


class _StubMarketAdapter:
    provider_name = "mock_binance"

    def __init__(
        self,
        bars: list[OHLCVBar] | None = None,
        *,
        fail_times: int = 0,
        delay_seconds: float = 0.0,
        malformed_quote: bool = False,
    ) -> None:
        self._bars = bars if bars is not None else _make_bars()
        self._fail_times = fail_times
        self._calls = 0
        self._delay = delay_seconds
        self._malformed_quote = malformed_quote
        self.closed = False

    def fetch_quote(self, symbol: str) -> Any:
        self._calls += 1
        if self._delay:
            time.sleep(self._delay)
        if self._calls <= self._fail_times:
            raise MarketDataError("temporary upstream outage")
        if self._malformed_quote:
            return {"unexpected": "dict_without_model_dump"}
        now = datetime.now(tz=UTC)
        return MarketQuote(
            symbol=symbol,
            asset_class=AssetClass.CRYPTO,
            last_price=95000.0,
            bid=94999.0,
            ask=95001.0,
            attribution=ProviderAttribution(
                provider=self.provider_name,
                endpoint="/api/v3/ticker/24hr",
                fetched_at=now,
                data_timestamp=now,
                freshness=DataFreshness.REAL_TIME,
            ),
        )

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        self._calls += 1
        if self._delay:
            time.sleep(self._delay)
        if self._calls <= self._fail_times:
            raise MarketDataError("temporary upstream outage")
        return self._bars[-limit:]

    def health_check(self) -> ProviderHealthStatus:
        return ProviderHealthStatus(
            provider=self.provider_name,
            healthy=True,
            latency_ms=12.0,
            checked_at=datetime.now(tz=UTC),
            message="OK",
        )

    def close(self) -> None:
        self.closed = True


class _StubNewsAdapter:
    provider_name = "mock_news"

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 10) -> list[RawNewsArticle]:
        now = datetime.now(tz=UTC)
        return [
            RawNewsArticle(
                external_id="news-1",
                provider=self.provider_name,
                headline="Bitcoin institutional inflows rise on ETF demand",
                summary="Spot ETF products recorded steady net inflows.",
                url="https://example.com/btc-etf",
                publisher="Reuters",
                published_at=now - timedelta(hours=1),
                retrieved_at=now,
                symbols=symbols or ["BTCUSDT"],
            )
        ][:limit]


class _StubCalendarAdapter:
    provider_name = "mock_cal"

    def fetch_details(self, start: datetime, end: datetime) -> list[CalendarEventDetail]:
        return [
            CalendarEventDetail(
                id="ev-1",
                title="US CPI YoY",
                country="US",
                currency="USD",
                scheduled_at_utc=start + timedelta(days=1),
                impact=EventImpact.HIGH,
                previous="2.7%",
                forecast="2.6%",
                provider=self.provider_name,
            )
        ]


def _seed_paper_and_tracker(state_dir: Path) -> str:
    paper = PaperTradingEngine(initial_balance=100_000.0)
    paper.save_state(state_dir / "paper_state.json")

    tracker = SignalTracker()
    now = datetime.now(tz=UTC)
    sig = StructuredTradeSignal(
        signal_id="SIG-TEST-1",
        asset="BTCUSDT",
        exchange_or_provider="mock_binance",
        market_type=AssetClass.CRYPTO,
        direction=TradeDecision.NO_TRADE,
        trading_style=TradingStyle.INTRADAY,
        timeframe=Timeframe.H1,
        data_timestamp=now,
        market_conditions="ranging",
        signal_expiry=now + timedelta(hours=4),
        confidence_assessment=ConfidenceAssessment(score=0.0, tier=ConfidenceTier.NONE),
        invalidation_conditions=["ADXR below trend threshold"],
    )
    tracker.record_signal(sig, market_regime="ranging")
    tracker.save(state_dir / "signal_tracker.json")
    return "SIG-TEST-1"


@pytest.mark.unit
def test_all_19_tools_succeed_and_serialize(tmp_path: Path) -> None:
    sig_id = _seed_paper_and_tracker(tmp_path)
    iface = TradeMindToolInterface(
        market_adapter=_StubMarketAdapter(),
        news_adapter=_StubNewsAdapter(),
        calendar_adapter=_StubCalendarAdapter(),
        state_dir=tmp_path,
    )
    assert len(iface.EXPOSED_TOOLS) == 28

    calls = [
        iface.resolve_instrument("BTCUSDT", market="crypto", provider="binance"),
        iface.get_market_data("BTCUSDT", market="crypto"),
        iface.get_historical_candles("BTCUSDT", market="crypto", timeframe="1h", limit=30),
        iface.get_market_status("BTCUSDT", market="crypto"),
        iface.get_market_news(["BTCUSDT"], market="crypto", limit=5),
        iface.get_economic_events(days_ahead=7),
        iface.analyze_news_context("BTCUSDT", market="crypto", limit=5),
        iface.analyze_market("BTCUSDT", market="crypto", timeframe="1h", limit=35),
        iface.calculate_indicators("BTCUSDT", market="crypto", timeframe="1h", limit=35),
        iface.analyze_market_structure("BTCUSDT", market="crypto", timeframe="1h", limit=35),
        iface.evaluate_strategies("BTCUSDT", market="crypto", timeframe="1h", limit=35),
        iface.calculate_risk("BTCUSDT", "LONG", 95000.0, 94000.0, market="crypto"),
        iface.generate_signal("BTCUSDT", market="crypto", timeframe="1h", limit=35),
        iface.explain_signal(sig_id),
        iface.get_signal_history("BTCUSDT", limit=10),
        iface.get_paper_account(),
        iface.get_open_positions(),
        iface.get_order_history(),
        iface.get_performance_report(),
    ]

    for resp in calls:
        assert resp["success"] is True, resp
        assert set(resp.keys()) == {
            "success",
            "market",
            "instrument",
            "timeframe",
            "data_timestamp",
            "data_status",
            "result",
            "warnings",
            "errors",
        }
        assert isinstance(resp["result"], dict)
        json.dumps(resp)

    iface.close()


@pytest.mark.unit
def test_input_validation_and_injection_rejection(tmp_path: Path) -> None:
    iface = TradeMindToolInterface(market_adapter=_StubMarketAdapter(), state_dir=tmp_path)

    bad_market = iface.get_market_data("BTCUSDT", market="alien_market")
    assert bad_market["success"] is False
    assert bad_market["errors"][0]["type"] == "TradeMindError"

    bad_tf = iface.get_historical_candles("BTCUSDT", market="crypto", timeframe="99z")
    assert bad_tf["success"] is False

    bad_dates = iface.get_historical_candles(
        "BTCUSDT",
        market="crypto",
        timeframe="1h",
        start_date="2026-12-10T00:00:00Z",
        end_date="2026-12-01T00:00:00Z",
    )
    assert bad_dates["success"] is False
    assert "date range" in bad_dates["errors"][0]["message"].lower()

    injection = iface.resolve_instrument("BTCUSDT; rm -rf /")
    assert injection["success"] is False
    assert "unsafe" in injection["errors"][0]["message"].lower()

    bad_limit = iface.get_historical_candles("BTCUSDT", limit=5000)
    assert bad_limit["success"] is False

    bad_dir = iface.calculate_risk("BTCUSDT", "SIDEWAYS", 100.0, 95.0)
    assert bad_dir["success"] is False


@pytest.mark.unit
def test_provider_unavailable_stale_malformed_timeout_retry_and_output_cap(tmp_path: Path) -> None:
    # Missing adapters return structured errors
    unconfigured = TradeMindToolInterface(state_dir=tmp_path)
    assert unconfigured.get_market_data("BTCUSDT")["success"] is False
    assert unconfigured.get_market_news()["success"] is False
    assert unconfigured.get_economic_events()["success"] is False

    # Stale candles surface explicit stale status & warning
    stale_bars = _make_bars(count=30, age_hours=72.0)
    stale_iface = TradeMindToolInterface(
        market_adapter=_StubMarketAdapter(bars=stale_bars),
        state_dir=tmp_path,
    )
    stale_resp = stale_iface.get_historical_candles("BTCUSDT", limit=30)
    assert stale_resp["success"] is True
    assert stale_resp["data_status"] == "stale"
    assert stale_resp["warnings"]

    # Malformed quote response returns structured error
    malformed_iface = TradeMindToolInterface(
        market_adapter=_StubMarketAdapter(malformed_quote=True),
        state_dir=tmp_path,
    )
    mal_resp = malformed_iface.get_market_data("BTCUSDT")
    assert mal_resp["success"] is False
    assert mal_resp["errors"]

    # Controlled retry succeeds after 1 transient failure
    retry_iface = TradeMindToolInterface(
        market_adapter=_StubMarketAdapter(fail_times=1),
        max_retries=1,
        state_dir=tmp_path,
    )
    assert retry_iface.get_market_data("BTCUSDT")["success"] is True

    # Timeout triggers clean structured failure
    slow_iface = TradeMindToolInterface(
        market_adapter=_StubMarketAdapter(delay_seconds=1.2),
        timeout_seconds=0.5,
        max_retries=0,
        state_dir=tmp_path,
    )
    slow_resp = slow_iface.get_market_data("BTCUSDT")
    assert slow_resp["success"] is False
    assert "timed out" in slow_resp["errors"][0]["message"].lower()

    # Output size limit truncates large candle list safely
    capped_iface = TradeMindToolInterface(
        market_adapter=_StubMarketAdapter(bars=_make_bars(count=50)),
        max_output_bytes=4096,
        state_dir=tmp_path,
    )
    capped_resp = capped_iface.get_historical_candles("BTCUSDT", limit=50)
    assert capped_resp["success"] is True
    assert len(capped_resp["result"]["candles"]) == 10
    assert capped_resp["result"]["candles_truncated"] is True


@pytest.mark.unit
def test_mcp_server_registration_and_graceful_shutdown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Missing mcp package raises ConfigurationError
    monkeypatch.setitem(sys.modules, "mcp", None)
    with pytest.raises(ConfigurationError):
        create_mcp_server(interface=TradeMindToolInterface(state_dir=tmp_path))

    # Stub FastMCP registers all 19 tools and closes adapters on shutdown
    registered: list[str] = []
    ran = {"called": False}

    class _FakeFastMCP:
        def __init__(self, name: str) -> None:
            self.name = name

        def add_tool(self, fn: Any) -> None:
            registered.append(fn.__name__)

        def run(self) -> None:
            ran["called"] = True

    fake_mcp = types.ModuleType("mcp")
    fake_server = types.ModuleType("mcp.server")
    fake_fastmcp = types.ModuleType("mcp.server.fastmcp")
    fake_fastmcp.FastMCP = _FakeFastMCP  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "mcp", fake_mcp)
    monkeypatch.setitem(sys.modules, "mcp.server", fake_server)
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)
    monkeypatch.setitem(sys.modules, "mcp.server.fastmcp", fake_fastmcp)

    adapter = _StubMarketAdapter()
    iface = TradeMindToolInterface(market_adapter=adapter, state_dir=tmp_path)
    run_mcp_server(interface=iface)

    assert ran["called"] is True
    assert adapter.closed is True
    assert registered == list(TradeMindToolInterface.EXPOSED_TOOLS)
