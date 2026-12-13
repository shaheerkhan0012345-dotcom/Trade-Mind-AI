"""Financial news provider adapters (Finnhub, NewsAPI, FMP, Official RSS)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, ClassVar

import httpx

from trademind.core.exceptions import MarketDataError, NewsIntegrationError
from trademind.core.models import NewsItem
from trademind.intelligence.market_data.base import BaseMarketDataAdapter, normalize_timestamp
from trademind.intelligence.news.schemas import RawNewsArticle


def _to_news_item(article: RawNewsArticle) -> NewsItem:
    return NewsItem(
        id=article.external_id,
        title=article.headline,
        source=article.publisher,
        published_at=article.published_at,
        url=article.url,
        symbols=article.raw_symbols,
        summary=article.summary,
    )


class _BaseNewsHTTPAdapter(BaseMarketDataAdapter):
    """Adapts MarketDataError from HTTP base into NewsIntegrationError."""

    def _news_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        try:
            return self._request_json("GET", path, params=params, headers=headers)
        except MarketDataError as exc:
            raise NewsIntegrationError(exc.message, context=exc.context) from exc


class FinnhubNewsAdapter(_BaseNewsHTTPAdapter):
    """Finnhub news adapter (/news and /company-news)."""

    provider_name = "finnhub_news"

    def __init__(
        self,
        *,
        base_url: str = "https://finnhub.io/api/v1",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise NewsIntegrationError("Finnhub news requires a non-empty API key.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["X-Finnhub-Token"] = self._api_key
        return headers

    def fetch_market_news(
        self, *, category: str = "general", limit: int = 20
    ) -> list[RawNewsArticle]:
        """Fetch market news from GET /news (general, forex, crypto, merger)."""
        rows = self._news_json("/news", params={"category": category})
        if not isinstance(rows, list):
            raise NewsIntegrationError("Unexpected Finnhub /news response.")
        articles: list[RawNewsArticle] = []
        for row in rows[:limit]:
            related = [s.strip() for s in str(row.get("related", "")).split(",") if s.strip()]
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("id", row.get("url", ""))),
                    headline=str(row["headline"]),
                    publisher=str(row.get("source", "Finnhub")),
                    url=str(row.get("url", "")),
                    published_at=normalize_timestamp(int(row["datetime"])),
                    summary=str(row.get("summary", "")),
                    raw_symbols=related,
                    raw_category=str(row.get("category", category)),
                )
            )
        return articles

    def fetch_company_news(
        self, symbol: str, *, days_back: int = 7, limit: int = 20
    ) -> list[RawNewsArticle]:
        """Fetch company news from GET /company-news."""
        clean_sym = symbol.strip().upper()
        end_dt = datetime.now(tz=UTC).date()
        start_dt = end_dt - timedelta(days=days_back)
        rows = self._news_json(
            "/company-news",
            params={"symbol": clean_sym, "from": start_dt.isoformat(), "to": end_dt.isoformat()},
        )
        if not isinstance(rows, list):
            raise NewsIntegrationError("Unexpected Finnhub /company-news response.")
        articles: list[RawNewsArticle] = []
        for row in rows[:limit]:
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("id", row.get("url", ""))),
                    headline=str(row["headline"]),
                    publisher=str(row.get("source", "Finnhub")),
                    url=str(row.get("url", "")),
                    published_at=normalize_timestamp(int(row["datetime"])),
                    summary=str(row.get("summary", "")),
                    raw_symbols=[clean_sym],
                    raw_category="company",
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        """NewsProvider Protocol implementation."""
        if symbols:
            raw = self.fetch_company_news(symbols[0], limit=limit)
        else:
            raw = self.fetch_market_news(limit=limit)
        return [_to_news_item(a) for a in raw]


class NewsAPIAdapter(_BaseNewsHTTPAdapter):
    """NewsAPI.org v2 adapter (/v2/everything and /v2/top-headlines)."""

    provider_name = "newsapi"

    def __init__(
        self,
        *,
        base_url: str = "https://newsapi.org/v2",
        api_key: str,
        developer_tier: bool = True,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise NewsIntegrationError("NewsAPI requires a non-empty API key.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )
        self._developer_tier = developer_tier

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["X-Api-Key"] = self._api_key
        return headers

    def fetch_everything(self, query: str, *, limit: int = 20) -> list[RawNewsArticle]:
        """Search articles via GET /v2/everything."""
        if not query.strip():
            raise NewsIntegrationError("NewsAPI query must be non-empty.")
        payload = self._news_json(
            "/everything",
            params={"q": query, "sortBy": "publishedAt", "pageSize": min(limit, 100)},
        )
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise NewsIntegrationError("NewsAPI /everything failed.", context={"query": query})
        articles: list[RawNewsArticle] = []
        for row in payload.get("articles", [])[:limit]:
            source_name = (row.get("source") or {}).get("name", "NewsAPI")
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("url", "")),
                    headline=str(row.get("title", "")),
                    publisher=str(source_name),
                    url=str(row.get("url", "")),
                    published_at=normalize_timestamp(str(row["publishedAt"])),
                    summary=str(row.get("description") or ""),
                    is_delayed=self._developer_tier,
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        query = " OR ".join(symbols) if symbols else "financial markets OR central bank"
        return [_to_news_item(a) for a in self.fetch_everything(query, limit=limit)]


class FMPNewsAdapter(_BaseNewsHTTPAdapter):
    """Financial Modeling Prep /stable/news/ adapter for crypto and forex."""

    provider_name = "fmp_news"

    def __init__(
        self,
        *,
        base_url: str = "https://financialmodelingprep.com/stable",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise NewsIntegrationError("FMP news requires a non-empty API key.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

    def _default_headers(self) -> dict[str, str]:
        headers = super()._default_headers()
        if self._api_key:
            headers["apikey"] = self._api_key
        return headers

    def fetch_latest(self, *, market: str = "crypto", limit: int = 20) -> list[RawNewsArticle]:
        """Fetch latest news from /stable/news/crypto-latest or /stable/news/forex-latest."""
        endpoint = "/news/forex-latest" if market == "forex" else "/news/crypto-latest"
        rows = self._news_json(endpoint, params={"page": 0, "limit": min(limit, 250)})
        if not isinstance(rows, list):
            raise NewsIntegrationError(
                "Unexpected FMP news payload.", context={"endpoint": endpoint}
            )
        articles: list[RawNewsArticle] = []
        for row in rows[:limit]:
            sym = row.get("symbol")
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("url", "")),
                    headline=str(row.get("title", "")),
                    publisher=str(row.get("site") or row.get("publisher") or "FMP"),
                    url=str(row.get("url", "")),
                    published_at=normalize_timestamp(str(row["publishedDate"])),
                    summary=str(row.get("text", "")),
                    raw_symbols=[str(sym).upper()] if sym else [],
                    raw_category=market,
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        _ = symbols
        return [_to_news_item(a) for a in self.fetch_latest(limit=limit)]


class OfficialRSSNewsAdapter:
    """Parser for official Central Bank (Fed, ECB) and Regulatory (SEC) RSS/Atom XML feeds."""

    provider_name = "official_rss"

    OFFICIAL_FEEDS: ClassVar[dict[str, tuple[str, str]]] = {
        "fed_press": ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
        "fed_monetary": (
            "Federal Reserve",
            "https://www.federalreserve.gov/feeds/press_monetary.xml",
        ),
        "ecb_press": ("European Central Bank", "https://www.ecb.europa.eu/rss/press.xml"),
        "sec_press": ("U.S. SEC", "https://www.sec.gov/news/pressreleases.rss"),
    }

    def __init__(
        self,
        *,
        user_agent: str = "TradeMindAI/0.1.0 (contact@trademind.local)",
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout_seconds,
            headers={"User-Agent": user_agent, "Accept": "application/rss+xml, application/xml"},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def fetch_feed(
        self, feed_key_or_url: str, *, publisher_override: str | None = None, limit: int = 20
    ) -> list[RawNewsArticle]:
        """Fetch and parse an official RSS 2.0 XML feed."""
        if feed_key_or_url in self.OFFICIAL_FEEDS:
            publisher, url = self.OFFICIAL_FEEDS[feed_key_or_url]
        else:
            publisher = publisher_override or "Official RSS"
            url = feed_key_or_url

        try:
            resp = self._client.get(url)
        except httpx.HTTPError as exc:
            raise NewsIntegrationError("Failed to fetch RSS feed.", context={"url": url}) from exc

        if resp.status_code >= 400:
            raise NewsIntegrationError(
                f"RSS feed returned HTTP {resp.status_code}.",
                context={"url": url, "status_code": resp.status_code},
            )

        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError as exc:
            raise NewsIntegrationError("Invalid XML in RSS feed.", context={"url": url}) from exc

        items = root.findall(".//item")
        articles: list[RawNewsArticle] = []
        for item in items[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            desc = (item.findtext("description") or "").strip()
            if not title or not link:
                continue
            try:
                pub_dt = (
                    parsedate_to_datetime(pub_raw).astimezone(UTC)
                    if pub_raw
                    else datetime.now(tz=UTC)
                )
            except (ValueError, TypeError):
                pub_dt = datetime.now(tz=UTC)

            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=link,
                    headline=title,
                    publisher=publisher,
                    url=link,
                    published_at=pub_dt,
                    summary=desc,
                    raw_category="official_regulatory",
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        _ = symbols
        return [_to_news_item(a) for a in self.fetch_feed("fed_monetary", limit=limit)]


class MarketNewsAPIAdapter(_BaseNewsHTTPAdapter):
    """StockNewsAPI / MarketNewsAPI REST adapter (https://stocknewsapi.com/api/v1)."""

    provider_name = "marketnewsapi"

    def __init__(
        self,
        *,
        base_url: str = "https://stocknewsapi.com/api/v1",
        api_key: str,
        timeout_seconds: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise NewsIntegrationError("MarketNewsAPI requires a non-empty API token.")
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

    def fetch_ticker_or_general_news(
        self, *, tickers: list[str] | None = None, limit: int = 20
    ) -> list[RawNewsArticle]:
        """Fetch ticker news (tickers=AAPL,MSFT) or general market news (section=general)."""
        params: dict[str, Any] = {
            "items": min(max(limit, 1), 100),
            "token": self._api_key,
        }
        if tickers:
            params["tickers"] = ",".join(t.strip().upper() for t in tickers if t.strip())
        else:
            params["section"] = "general"

        payload = self._news_json("", params=params)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            raise NewsIntegrationError("Unexpected MarketNewsAPI response payload.")

        articles: list[RawNewsArticle] = []
        for row in rows[:limit]:
            raw_date = str(row.get("date", ""))
            try:
                pub_dt = (
                    parsedate_to_datetime(raw_date).astimezone(UTC)
                    if raw_date
                    else datetime.now(tz=UTC)
                )
            except (ValueError, TypeError):
                pub_dt = normalize_timestamp(raw_date) if raw_date else datetime.now(tz=UTC)
            raw_syms = [str(t).upper() for t in row.get("tickers", [])]
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("news_url", row.get("title", ""))),
                    headline=str(row.get("title", "")),
                    publisher=str(row.get("source_name", "MarketNewsAPI")),
                    url=str(row.get("news_url", "")),
                    published_at=pub_dt,
                    summary=str(row.get("text", "")),
                    raw_symbols=raw_syms,
                    raw_category="stocks",
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        articles = self.fetch_ticker_or_general_news(tickers=symbols, limit=limit)
        return [_to_news_item(a) for a in articles]
