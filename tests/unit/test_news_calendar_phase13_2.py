"""Deterministic fixture tests for Phase 13.2 Real News & Economic Intelligence.

NOTE: All HTTP payloads and XML feeds in this file are deterministic test fixtures,
not live news or real market events.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from trademind.core.exceptions import CalendarIntegrationError, NewsIntegrationError
from trademind.core.models import AssetClass, EventImpact
from trademind.intelligence.calendar import (
    CalendarEventDetail,
    CalendarStore,
    FinnhubCalendarAdapter,
    FREDAdapter,
    assess_event_impact,
)
from trademind.intelligence.news import (
    FinancialEventType,
    FinnhubNewsAdapter,
    FMPNewsAdapter,
    MarketNewsAPIAdapter,
    NewsAPIAdapter,
    NewsCategory,
    NewsProcessor,
    NewsStore,
    OfficialRSSNewsAdapter,
    RawNewsArticle,
    SentimentLabel,
    classify_financial_event,
    normalize_url,
    score_asset_sentiment,
)


@pytest.mark.unit
def test_news_auth_and_provider_failures() -> None:
    with pytest.raises(NewsIntegrationError):
        FinnhubNewsAdapter(api_key="   ")
    with pytest.raises(CalendarIntegrationError):
        FinnhubCalendarAdapter(api_key="")

    def unauthorized_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Invalid API key"})

    fh = FinnhubNewsAdapter(
        api_key="bad-key",
        transport=httpx.MockTransport(unauthorized_handler),
    )
    with pytest.raises(NewsIntegrationError):
        fh.fetch_market_news()

    def server_err_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    rss = OfficialRSSNewsAdapter(
        max_retries=0,
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(server_err_handler),
    )
    with pytest.raises(NewsIntegrationError):
        rss.fetch_feed("fed_monetary")


@pytest.mark.unit
def test_rss_and_atom_parsing_including_missing_timestamp() -> None:
    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>EDGAR Current Filings</title>
      <entry>
        <title>8-K - Apple Inc. (0000320193)</title>
        <link href="https://www.sec.gov/Archives/edgar/data/320193/example.htm"/>
        <updated>2026-12-13T15:00:00Z</updated>
        <summary>Current report filing.</summary>
      </entry>
      <entry>
        <title>10-Q - Missing Date Filing</title>
        <link href="https://www.sec.gov/Archives/edgar/data/320193/missing.htm"/>
        <summary>Filing without timestamp.</summary>
      </entry>
    </feed>"""

    rss = OfficialRSSNewsAdapter(
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, text=atom_xml)),
    )
    articles = rss.fetch_feed("sec_filings", limit=10)
    assert len(articles) == 2
    assert articles[0].publisher == "U.S. SEC"
    assert articles[0].timestamp_missing is False
    assert articles[0].published_at == datetime(2026, 12, 13, 15, 0, tzinfo=UTC)
    assert articles[0].retrieved_at is not None
    assert articles[1].timestamp_missing is True


@pytest.mark.unit
def test_news_provider_pagination_and_date_filters() -> None:
    captured_params: dict[str, str] = {}

    def na_handler(req: httpx.Request) -> httpx.Response:
        captured_params.update(dict(req.url.params))
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "articles": [
                    {
                        "source": {"name": "Reuters"},
                        "title": "CPI inflation cools in November",
                        "description": "Consumer prices rose less than forecast.",
                        "url": "https://example.com/cpi?utm_source=test",
                        "publishedAt": "2026-12-13T13:30:00Z",
                    }
                ],
            },
        )

    na = NewsAPIAdapter(
        api_key="na-key",
        transport=httpx.MockTransport(na_handler),
    )
    start = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)
    end = datetime(2026, 12, 13, 23, 59, tzinfo=UTC)
    items = na.fetch_everything("CPI", page=2, language="en", date_from=start, date_to=end)
    assert len(items) == 1
    assert captured_params["page"] == "2"
    assert captured_params["language"] == "en"
    assert "from" in captured_params and "to" in captured_params

    fmp = FMPNewsAdapter(
        api_key="fmp-key",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=[])),
    )
    assert fmp.fetch_latest(market="crypto", page=1, date_from=start, date_to=end) == []

    mna = MarketNewsAPIAdapter(
        api_key="mna-key",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []})),
    )
    assert mna.fetch_ticker_or_general_news(tickers=["AAPL"], page=2) == []


@pytest.mark.unit
def test_url_normalization_dedup_stale_and_future_rejection() -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    assert (
        normalize_url("HTTPS://Example.COM/news/btc/?utm_source=x&id=1&fbclid=2")
        == "https://example.com/news/btc?id=1"
    )

    articles = [
        RawNewsArticle(
            provider="finnhub_news",
            external_id="1",
            headline="Bitcoin spot ETF sees record institutional inflows",
            publisher="Reuters",
            url="https://example.com/etf?utm_source=fh",
            published_at=now - timedelta(hours=1),
            raw_symbols=["BTC"],
        ),
        RawNewsArticle(
            provider="newsapi",
            external_id="2",
            headline="Bitcoin spot ETF sees record institutional inflows today",
            publisher="MarketWatch",
            url="https://other.com/etf-copy",
            published_at=now - timedelta(minutes=50),
            raw_symbols=["BTC"],
        ),
        RawNewsArticle(
            provider="fmp_news",
            external_id="3",
            headline="SEC approves new Ethereum custody rules",
            publisher="U.S. SEC",
            url="https://sec.gov/eth-custody",
            published_at=now - timedelta(hours=2),
            raw_symbols=["ETH"],
        ),
        RawNewsArticle(
            provider="fmp_news",
            external_id="4",
            headline="Stale article from last week",
            publisher="Blog",
            url="https://blog.com/old",
            published_at=now - timedelta(hours=120),
        ),
        RawNewsArticle(
            provider="fmp_news",
            external_id="5",
            headline="Future timestamp article",
            publisher="Blog",
            url="https://blog.com/future",
            published_at=now + timedelta(hours=2),
        ),
    ]

    proc = NewsProcessor()
    items = proc.process(articles, now=now, max_age_hours=72.0, filter_stale=False)
    # Future article rejected; near-duplicate grouped into #1
    assert len(items) == 3
    etf_item = next(i for i in items if "ETF" in i.headline)
    assert etf_item.duplicate_count == 2
    assert set(etf_item.duplicate_sources) == {"finnhub_news", "newsapi"}
    stale_item = next(i for i in items if "Stale" in i.headline)
    assert stale_item.is_stale is True

    filtered = proc.process(articles, now=now, max_age_hours=72.0, filter_stale=True)
    assert all(not i.is_stale for i in filtered)
    assert len(filtered) == 2


@pytest.mark.unit
def test_event_classification_asset_sentiment_and_relevance() -> None:
    assert (
        classify_financial_event("fomc announces hawkish rate hike of 25 bps")
        == FinancialEventType.MONETARY_POLICY
    )
    assert (
        classify_financial_event("us cpi inflation cools below forecast")
        == FinancialEventType.INFLATION
    )
    assert (
        classify_financial_event("major defi protocol suffers $50m hack exploit")
        == FinancialEventType.CRYPTO_SECURITY_INCIDENT
    )
    assert (
        classify_financial_event("apple quarterly earnings eps beats consensus")
        == FinancialEventType.CORPORATE_EARNINGS
    )

    # Hawkish rate hike: bullish for USD forex, bearish for BTC/equities
    usd_lbl, usd_score = score_asset_sentiment(
        "fed signals hawkish rate hike", target_symbol="USDJPY", asset_class=AssetClass.FOREX
    )
    btc_lbl, btc_score = score_asset_sentiment(
        "fed signals hawkish rate hike", target_symbol="BTCUSDT", asset_class=AssetClass.CRYPTO
    )
    assert usd_lbl == SentimentLabel.BULLISH and usd_score > 0
    assert btc_lbl == SentimentLabel.BEARISH and btc_score < 0

    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    btc_art = RawNewsArticle(
        provider="finnhub_news",
        external_id="btc-1",
        headline="Bitcoin ETF inflows accelerate",
        publisher="Reuters",
        url="https://example.com/btc1",
        published_at=now - timedelta(hours=1),
        raw_symbols=["BTC"],
    )
    proc = NewsProcessor()
    matched = proc.process(
        [btc_art], now=now, target_symbol="BTC", target_asset_class=AssetClass.CRYPTO
    )[0]
    unmatched = proc.process(
        [btc_art], now=now, target_symbol="AAPL", target_asset_class=AssetClass.EQUITY
    )[0]
    assert matched.relevance_score > unmatched.relevance_score


@pytest.mark.unit
def test_calendar_impact_intelligence_and_missing_values() -> None:
    now = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    pending_cpi = CalendarEventDetail(
        id="ev-1",
        title="US CPI YoY",
        country="US",
        currency="USD",
        scheduled_at_utc=now + timedelta(hours=2),
        impact=EventImpact.HIGH,
        previous="3.1%",
        forecast="3.0%",
        actual=None,
        provider="finnhub_calendar",
    )
    assessed = assess_event_impact(pending_cpi, target_currency="USD", now=now)
    assert assessed.impact_classification == EventImpact.HIGH
    assert "imminent_release" in assessed.impact_explanation
    assert assessed.actual is None

    def fred_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "observations": [
                    {"date": "2026-12-01", "value": "."},
                    {"date": "2026-11-01", "value": "4.50"},
                ]
            },
        )

    fred = FREDAdapter(api_key="f" * 32, transport=httpx.MockTransport(fred_handler))
    obs = fred.fetch_series("FEDFUNDS")
    assert len(obs) == 1
    assert obs[0].actual == "4.50"


@pytest.mark.unit
def test_news_and_calendar_persistent_stores(tmp_path: Path) -> None:
    now = datetime(2026, 12, 13, 18, 0, tzinfo=UTC)
    proc = NewsProcessor()
    items = proc.process(
        [
            RawNewsArticle(
                provider="finnhub_news",
                external_id="n1",
                headline="Bitcoin rallies on ETF inflows",
                publisher="Reuters",
                url="https://example.com/n1",
                published_at=now - timedelta(hours=2),
                raw_symbols=["BTC"],
            ),
            RawNewsArticle(
                provider="fmp_news",
                external_id="n2",
                headline="Gold steady before CPI release",
                publisher="Bloomberg",
                url="https://example.com/n2",
                published_at=now - timedelta(hours=30),
                raw_symbols=["GC"],
            ),
        ],
        now=now,
    )

    news_store = NewsStore(tmp_path / "news.json")
    assert news_store.save_items(items) == 2
    assert news_store.save_items(items) == 0  # duplicate prevention

    assert len(news_store.query(symbol="BTC")) == 1
    assert len(news_store.query(category=NewsCategory.CRYPTO)) == 1
    assert len(news_store.query(recent_hours=12, now=now)) == 1

    cal_store = CalendarStore(tmp_path / "cal.json")
    ev = CalendarEventDetail(
        id="c1",
        title="US CPI",
        country="US",
        currency="USD",
        scheduled_at_utc=now + timedelta(hours=3),
        impact=EventImpact.HIGH,
        provider="finnhub_calendar",
    )
    assert cal_store.save_events([ev]) == 1
    assert cal_store.save_events([ev]) == 0
    assert len(cal_store.query(currency="USD", impact=EventImpact.HIGH)) == 1
