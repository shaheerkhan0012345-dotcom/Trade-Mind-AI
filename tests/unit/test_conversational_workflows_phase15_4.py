"""Phase 15.4 tests for conversational market-analysis workflows across all 5 markets."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from trademind.core.exceptions import MarketDataError
from trademind.core.models import EventImpact, OHLCVBar, Timeframe
from trademind.intelligence.calendar.schemas import CalendarEventDetail
from trademind.intelligence.conversational_analysis import ConversationalMarketAnalyzer
from trademind.intelligence.news.schemas import RawNewsArticle
from trademind.intelligence.skill_router import ConversationalIntent, parse_conversational_intent


def _make_tf_bars(
    symbol: str,
    timeframe: Timeframe,
    count: int = 40,
    *,
    now: datetime,
    age_hours: float = 0.0,
) -> list[OHLCVBar]:
    step = {
        Timeframe.M15: timedelta(minutes=15),
        Timeframe.H1: timedelta(hours=1),
        Timeframe.H4: timedelta(hours=4),
        Timeframe.D1: timedelta(days=1),
        Timeframe.W1: timedelta(weeks=1),
    }.get(timeframe, timedelta(hours=1))
    ref = now - timedelta(hours=age_hours)
    bars: list[OHLCVBar] = []
    for i in range(count):
        ts = ref - step * (count - i)
        base = 100.0 + i * 0.5
        bars.append(
            OHLCVBar(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=ts,
                open=base,
                high=base + 1.2,
                low=base - 0.8,
                close=base + 0.4,
                volume=500.0 + i * 5,
                provider="mock_provider",
            )
        )
    return bars


class _MultiMarketStubAdapter:
    provider_name = "mock_provider"

    def __init__(
        self,
        *,
        now: datetime,
        age_hours: float = 0.0,
        fail_for_symbol: str | None = None,
    ) -> None:
        self._now = now
        self._age_hours = age_hours
        self._fail_for_symbol = fail_for_symbol

    def fetch_ohlcv(self, symbol: str, timeframe: Timeframe, limit: int = 100) -> list[OHLCVBar]:
        if self._fail_for_symbol and symbol == self._fail_for_symbol:
            raise MarketDataError(f"Provider outage for {symbol}")
        return _make_tf_bars(
            symbol, timeframe, count=min(limit, 45), now=self._now, age_hours=self._age_hours
        )


class _StubNews:
    def fetch_news(self, symbols: list[str] | None = None, limit: int = 10) -> list[RawNewsArticle]:
        now = datetime.now(tz=UTC)
        sym = symbols[0] if symbols else "BTCUSDT"
        return [
            RawNewsArticle(
                external_id=f"n-{sym}",
                provider="mock_news",
                headline=f"{sym} liquidity and institutional volume update",
                summary="Market participants monitor macro releases.",
                url=f"https://example.com/{sym}",
                publisher="Reuters",
                published_at=now - timedelta(hours=1),
                retrieved_at=now,
                symbols=[sym],
            )
        ][:limit]


class _StubCalendar:
    def fetch_details(self, start: datetime, end: datetime) -> list[CalendarEventDetail]:
        return [
            CalendarEventDetail(
                id="cal-1",
                title="FOMC Rate Decision",
                country="US",
                currency="USD",
                scheduled_at_utc=start + timedelta(hours=12),
                impact=EventImpact.HIGH,
                previous="4.50%",
                forecast="4.50%",
                provider="mock_cal",
            )
        ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("query", "expected_intent", "expected_market", "expected_symbols", "expected_tf"),
    [
        ("Analyze Bitcoin.", ConversationalIntent.ANALYZE_INSTRUMENT, "crypto", ["BTCUSDT"], None),
        (
            "Analyze BTCUSDT on 15m.",
            ConversationalIntent.ANALYZE_INSTRUMENT,
            "crypto",
            ["BTCUSDT"],
            Timeframe.M15,
        ),
        (
            "Analyze ETHUSDT on 4h.",
            ConversationalIntent.ANALYZE_INSTRUMENT,
            "crypto",
            ["ETHUSDT"],
            Timeframe.H4,
        ),
        (
            "Analyze EURUSD on 1h.",
            ConversationalIntent.ANALYZE_INSTRUMENT,
            "forex",
            ["EUR/USD"],
            Timeframe.H1,
        ),
        ("Analyze gold.", ConversationalIntent.ANALYZE_INSTRUMENT, "commodity", ["GC"], None),
        ("Analyze Apple stock.", ConversationalIntent.ANALYZE_INSTRUMENT, "equity", ["AAPL"], None),
        (
            "Analyze the NASDAQ 100.",
            ConversationalIntent.ANALYZE_INSTRUMENT,
            "index",
            ["NDX"],
            None,
        ),
        ("Analyze crude oil.", ConversationalIntent.ANALYZE_INSTRUMENT, "commodity", ["CL"], None),
        (
            "Compare BTC and ETH.",
            ConversationalIntent.COMPARE_INSTRUMENTS,
            "crypto",
            ["BTCUSDT", "ETHUSDT"],
            None,
        ),
        ("Analyze the forex market.", ConversationalIntent.SCAN_MARKET, "forex", [], None),
        (
            "Find possible trading opportunities.",
            ConversationalIntent.CLARIFICATION_NEEDED,
            None,
            [],
            None,
        ),
    ],
)
def test_natural_language_request_parsing(
    query: str,
    expected_intent: ConversationalIntent,
    expected_market: str | None,
    expected_symbols: list[str],
    expected_tf: Timeframe | None,
) -> None:
    parsed = parse_conversational_intent(query)
    assert parsed.intent == expected_intent
    if expected_market is not None:
        assert parsed.market_category is not None
        assert parsed.market_category.value == expected_market
    if expected_symbols:
        assert parsed.instruments == expected_symbols
    if expected_tf is not None:
        assert parsed.timeframe == expected_tf


@pytest.mark.unit
@pytest.mark.parametrize(
    ("query", "expected_market", "expected_symbol"),
    [
        ("Analyze BTCUSDT on 15m.", "crypto", "BTCUSDT"),
        ("Analyze EURUSD on 1h.", "forex", "EUR/USD"),
        ("Analyze Apple stock.", "equity", "AAPL"),
        ("Analyze the NASDAQ 100.", "index", "NDX"),
        ("Analyze gold.", "commodity", "GC"),
    ],
)
def test_workflow_across_all_5_markets_with_mtf_news_and_calendar(
    query: str,
    expected_market: str,
    expected_symbol: str,
) -> None:
    now = datetime.now(tz=UTC)
    analyzer = ConversationalMarketAnalyzer(
        market_adapter=_MultiMarketStubAdapter(now=now),
        news_adapter=_StubNews(),
        calendar_adapter=_StubCalendar(),
    )
    res = analyzer.analyze_request(query, now=now)

    assert res.status in ("completed", "limited")
    assert len(res.analyses) == 1
    out = res.analyses[0]
    assert out.market == expected_market
    assert out.instrument == expected_symbol
    assert out.reference_price is not None
    assert out.price_timestamp is not None
    assert out.higher_timeframe is not None
    assert out.timeframe in out.multi_timeframe
    assert out.higher_timeframe in out.multi_timeframe
    assert "rsi_14" in out.indicators
    assert "adx_14" in out.indicators
    assert "atr_14" in out.indicators
    assert out.strategy_evaluations
    assert out.news_context
    assert any("FOMC Rate Decision" in w for w in out.economic_event_warnings)
    assert out.conclusion.measured_facts
    assert out.conclusion.interpretation


@pytest.mark.unit
def test_compare_and_scan_workflows() -> None:
    now = datetime.now(tz=UTC)
    analyzer = ConversationalMarketAnalyzer(market_adapter=_MultiMarketStubAdapter(now=now))

    comp = analyzer.analyze_request("Compare BTC and ETH.", now=now)
    assert comp.status == "completed"
    assert len(comp.analyses) == 2
    assert comp.comparison_summary is not None
    assert comp.comparison_summary["instruments"] == ["BTCUSDT", "ETHUSDT"]

    scan = analyzer.analyze_request(
        "Analyze the forex market.", timeframe_override=Timeframe.H1, now=now
    )
    assert scan.status == "completed"
    assert [a.instrument for a in scan.analyses] == ["EUR/USD", "GBP/USD"]


@pytest.mark.unit
def test_ambiguous_provider_failure_stale_data_and_missing_news() -> None:
    now = datetime.now(tz=UTC)

    # Ambiguous request asks clarification
    analyzer_ok = ConversationalMarketAnalyzer(market_adapter=_MultiMarketStubAdapter(now=now))
    ambig = analyzer_ok.analyze_request("Analyze XYZ999UNKNOWN", now=now)
    assert ambig.status == "clarification_needed"
    assert ambig.clarification_question

    # Missing news/calendar still completes technical analysis with explicit limitations
    no_news = analyzer_ok.analyze_request("Analyze BTCUSDT on 1h.", now=now)
    assert no_news.status == "completed"
    assert any("News adapter not configured" in lim for lim in no_news.analyses[0].limitations)
    assert any(
        "Economic calendar adapter not configured" in lim for lim in no_news.analyses[0].limitations
    )

    # Unconfigured market adapter fails cleanly
    no_mkt = ConversationalMarketAnalyzer()
    failed_no_mkt = no_mkt.analyze_request("Analyze BTCUSDT on 1h.", now=now)
    assert failed_no_mkt.status == "failed"

    # Provider outage fails cleanly without fabricating prices
    failing = ConversationalMarketAnalyzer(
        market_adapter=_MultiMarketStubAdapter(now=now, fail_for_symbol="BTCUSDT")
    )
    failed_res = failing.analyze_request("Analyze BTCUSDT on 1h.", now=now)
    assert failed_res.status == "failed"
    assert failed_res.analyses == []

    # Stale market data marks status="limited" and data_quality="stale"
    stale = ConversationalMarketAnalyzer(
        market_adapter=_MultiMarketStubAdapter(now=now, age_hours=72.0)
    )
    stale_res = stale.analyze_request("Analyze BTCUSDT on 1h.", now=now)
    assert stale_res.status == "limited"
    assert stale_res.analyses[0].data_quality == "stale"
    assert any("STALE" in lim for lim in stale_res.analyses[0].limitations)
