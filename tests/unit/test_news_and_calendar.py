"""Deterministic fixture tests for Global Financial News and Economic Calendar."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from trademind.core.exceptions import CalendarIntegrationError, NewsIntegrationError
from trademind.core.interfaces import CalendarProvider, NewsProvider
from trademind.core.models import EventImpact, OHLCVBar, Timeframe
from trademind.intelligence.calendar import (
    FinnhubCalendarAdapter,
    FMPCalendarAdapter,
    TradingEconomicsCalendarAdapter,
    build_economic_calendar_report,
)
from trademind.intelligence.news import (
    FinnhubNewsAdapter,
    FMPNewsAdapter,
    NewsAPIAdapter,
    NewsBriefingGenerator,
    NewsCategory,
    NewsProcessor,
    OfficialRSSNewsAdapter,
    RawNewsArticle,
    SentimentLabel,
    SourceCredibilityTier,
)


@pytest.mark.unit
def test_news_provider_adapters_and_rss() -> None:
    now = datetime.now(tz=UTC)
    now_sec = int(now.timestamp())

    def fh_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/v1/news":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 101,
                        "category": "crypto",
                        "datetime": now_sec,
                        "headline": "Bitcoin ETF inflows surge on institutional demand",
                        "related": "BTC",
                        "source": "Reuters",
                        "summary": "Spot Bitcoin ETFs saw strong inflows.",
                        "url": "https://example.com/btc-etf",
                    }
                ],
            )
        return httpx.Response(404)

    def newsapi_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("X-Api-Key") == "na-key"
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "articles": [
                    {
                        "source": {"name": "MarketWatch"},
                        "title": "Crude oil rallies after OPEC supply cut",
                        "description": "OPEC announced output reductions.",
                        "url": "https://example.com/opec",
                        "publishedAt": now.isoformat(),
                    }
                ],
            },
        )

    def fmp_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "title": "EUR/USD steady ahead of ECB decision",
                    "publishedDate": now.isoformat(),
                    "site": "Bloomberg",
                    "url": "https://example.com/ecb",
                    "symbol": "EURUSD",
                    "text": "Traders await ECB rate policy.",
                }
            ],
        )

    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Federal Reserve</title>
      <item>
        <title>Federal Reserve issues FOMC statement</title>
        <link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261213a.htm</link>
        <pubDate>Sun, 13 Dec 2026 19:00:00 GMT</pubDate>
        <description>The Committee maintained the target range for rates.</description>
      </item>
    </channel></rss>"""

    def rss_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=rss_xml)

    fh = FinnhubNewsAdapter(api_key="fh-key", transport=httpx.MockTransport(fh_handler))
    na = NewsAPIAdapter(
        api_key="na-key", developer_tier=True, transport=httpx.MockTransport(newsapi_handler)
    )
    fmp = FMPNewsAdapter(api_key="fmp-key", transport=httpx.MockTransport(fmp_handler))
    rss = OfficialRSSNewsAdapter(transport=httpx.MockTransport(rss_handler))

    assert isinstance(fh, NewsProvider)
    assert isinstance(na, NewsProvider)
    assert isinstance(fmp, NewsProvider)
    assert isinstance(rss, NewsProvider)

    assert len(fh.fetch_market_news(category="crypto")) == 1
    na_articles = na.fetch_everything("oil")
    assert na_articles[0].is_delayed is True
    assert len(fmp.fetch_latest(market="forex")) == 1
    rss_articles = rss.fetch_feed("fed_monetary")
    assert rss_articles[0].publisher == "Federal Reserve"

    with pytest.raises(NewsIntegrationError):
        FinnhubNewsAdapter(api_key=" ")

    fh.close()
    na.close()
    fmp.close()
    rss.close()


@pytest.mark.unit
def test_news_processor_ai_analysis_and_briefings() -> None:
    now = datetime(2026, 12, 13, 20, 0, tzinfo=UTC)
    articles = [
        RawNewsArticle(
            provider="finnhub_news",
            external_id="1",
            headline="Bitcoin ETF inflows surge as institutional demand grows",
            publisher="Reuters",
            url="https://example.com/1",
            published_at=now - timedelta(hours=1),
            summary="Spot ETF inflows reached record levels.",
            raw_symbols=["BTC"],
            raw_category="crypto",
        ),
        # Duplicate headline (should be deduplicated)
        RawNewsArticle(
            provider="fmp_news",
            external_id="2",
            headline="Bitcoin ETF inflows surge as institutional demand grows!",
            publisher="Blog",
            url="https://example.com/2",
            published_at=now - timedelta(minutes=30),
        ),
        # Future timestamp > 15m (should be rejected)
        RawNewsArticle(
            provider="newsapi",
            external_id="3",
            headline="Future fake headline",
            publisher="Unknown",
            url="https://example.com/3",
            published_at=now + timedelta(hours=2),
        ),
        # Delayed developer-tier item (excluded from breaking_news_briefing)
        RawNewsArticle(
            provider="newsapi",
            external_id="4",
            headline="AAPL beats earnings expectations with strong revenue growth",
            publisher="CNBC",
            url="https://example.com/4",
            published_at=now - timedelta(hours=2),
            raw_symbols=["AAPL"],
            is_delayed=True,
        ),
    ]

    btc_bars = [
        OHLCVBar(
            symbol="BTC",
            timeframe=Timeframe.H1,
            timestamp=now - timedelta(hours=2),
            open=94000,
            high=94500,
            low=93800,
            close=94200,
            volume=100,
        ),
        OHLCVBar(
            symbol="BTC",
            timeframe=Timeframe.H1,
            timestamp=now,
            open=94200,
            high=96200,
            low=94100,
            close=96084,
            volume=250,
        ),
    ]

    processor = NewsProcessor()
    processed = processor.process(articles, now=now, bars_by_symbol={"BTC": btc_bars})
    assert len(processed) == 2
    btc_item = next(p for p in processed if "BTC" in p.extracted_assets)
    assert btc_item.category == NewsCategory.CRYPTO
    assert btc_item.credibility_tier == SourceCredibilityTier.TIER_1_WIRE
    assert btc_item.sentiment_label == SentimentLabel.BULLISH
    assert btc_item.importance == EventImpact.HIGH
    assert "+2.00%" in btc_item.correlation_note

    gen = NewsBriefingGenerator()
    daily = gen.daily_briefing(processed, now=now)
    assert len(daily.items) == 2
    assert len(daily.citations) == 2
    assert any("delayed feeds" in note for note in daily.data_limitations)

    breaking = gen.breaking_news_briefing(processed, now=now)
    assert len(breaking.items) == 1
    assert breaking.items[0].headline == btc_item.headline

    aapl_report = gen.asset_news_report("AAPL", processed, now=now)
    assert len(aapl_report.items) == 1
    assert aapl_report.items[0].observed_price_reaction.startswith(
        "Observed price reaction unavailable"
    )


@pytest.mark.unit
def test_economic_calendar_adapters_and_surprise_report() -> None:
    start = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    end = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)

    def fh_cal_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "economicCalendar": [
                    {
                        "country": "US",
                        "event": "US CPI YoY",
                        "time": "2026-12-11 13:30:00",
                        "impact": "high",
                        "prev": "2.6%",
                        "estimate": "2.7%",
                        "actual": "2.9%",
                    }
                ]
            },
        )

    def te_handler(req: httpx.Request) -> httpx.Response:
        assert req.headers.get("Authorization") == "te-key"
        return httpx.Response(
            200,
            json=[
                {
                    "CalendarId": "te-1",
                    "Country": "Euro Area",
                    "Currency": "EUR",
                    "Event": "ECB Interest Rate Decision",
                    "Date": "2026-12-12T13:15:00",
                    "Importance": 3,
                    "Previous": "3.25%",
                    "Forecast": "3.00%",
                    "Actual": None,
                }
            ],
        )

    fh_cal = FinnhubCalendarAdapter(api_key="fh-key", transport=httpx.MockTransport(fh_cal_handler))
    te_cal = TradingEconomicsCalendarAdapter(
        api_key="te-key", transport=httpx.MockTransport(te_handler)
    )

    assert isinstance(fh_cal, CalendarProvider)
    assert isinstance(te_cal, CalendarProvider)
    assert len(fh_cal.fetch_events(start, end)) == 1

    details = fh_cal.fetch_details(start, end) + te_cal.fetch_details(start, end)
    report = build_economic_calendar_report(details, start, end)
    assert report.high_impact_count == 2
    cpi_ev = report.events[0]
    assert cpi_ev.surprise_direction == "positive"
    assert cpi_ev.surprise_value == pytest.approx(0.2, abs=1e-6)
    ecb_ev = report.events[1]
    assert ecb_ev.surprise_direction == "pending"

    with pytest.raises(CalendarIntegrationError):
        FMPCalendarAdapter(api_key="")

    fh_cal.close()
    te_cal.close()
