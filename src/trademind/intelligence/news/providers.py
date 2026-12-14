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
        self,
        *,
        category: str = "general",
        limit: int = 20,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RawNewsArticle]:
        """Fetch market news from GET /news (general, forex, crypto, merger)."""
        rows = self._news_json("/news", params={"category": category})
        if not isinstance(rows, list):
            raise NewsIntegrationError("Unexpected Finnhub /news response.")
        retrieved_at = datetime.now(tz=UTC)
        articles: list[RawNewsArticle] = []
        for row in rows:
            pub_dt = normalize_timestamp(int(row["datetime"]))
            if date_from and pub_dt < date_from.astimezone(UTC):
                continue
            if date_to and pub_dt > date_to.astimezone(UTC):
                continue
            related = [s.strip() for s in str(row.get("related", "")).split(",") if s.strip()]
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("id", row.get("url", ""))),
                    headline=str(row["headline"]),
                    publisher=str(row.get("source", "Finnhub")),
                    url=str(row.get("url", "")),
                    published_at=pub_dt,
                    retrieved_at=retrieved_at,
                    summary=str(row.get("summary", "")),
                    raw_symbols=related,
                    raw_category=str(row.get("category", category)),
                )
            )
            if len(articles) >= limit:
                break
        return articles

    def fetch_company_news(
        self,
        symbol: str,
        *,
        days_back: int = 7,
        limit: int = 20,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RawNewsArticle]:
        """Fetch company news from GET /company-news."""
        clean_sym = symbol.strip().upper()
        end_dt = date_to.astimezone(UTC).date() if date_to else datetime.now(tz=UTC).date()
        start_dt = (
            date_from.astimezone(UTC).date() if date_from else (end_dt - timedelta(days=days_back))
        )
        rows = self._news_json(
            "/company-news",
            params={"symbol": clean_sym, "from": start_dt.isoformat(), "to": end_dt.isoformat()},
        )
        if not isinstance(rows, list):
            raise NewsIntegrationError("Unexpected Finnhub /company-news response.")
        retrieved_at = datetime.now(tz=UTC)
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
                    retrieved_at=retrieved_at,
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

    def fetch_everything(
        self,
        query: str,
        *,
        limit: int = 20,
        page: int = 1,
        language: str = "en",
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RawNewsArticle]:
        """Search articles via GET /v2/everything with pagination and date filtering."""
        if not query.strip():
            raise NewsIntegrationError("NewsAPI query must be non-empty.")
        params: dict[str, Any] = {
            "q": query,
            "sortBy": "publishedAt",
            "pageSize": min(limit, 100),
            "page": max(page, 1),
            "language": language,
        }
        if date_from is not None:
            params["from"] = date_from.astimezone(UTC).isoformat()
        if date_to is not None:
            params["to"] = date_to.astimezone(UTC).isoformat()
        payload = self._news_json("/everything", params=params)
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise NewsIntegrationError("NewsAPI /everything failed.", context={"query": query})
        retrieved_at = datetime.now(tz=UTC)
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
                    retrieved_at=retrieved_at,
                    summary=str(row.get("description") or ""),
                    language=language,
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

    def fetch_latest(
        self,
        *,
        market: str = "crypto",
        limit: int = 20,
        page: int = 0,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RawNewsArticle]:
        """Fetch latest news from /stable/news/crypto-latest or /stable/news/forex-latest."""
        endpoint = "/news/forex-latest" if market == "forex" else "/news/crypto-latest"
        params: dict[str, Any] = {"page": max(page, 0), "limit": min(limit, 250)}
        if date_from is not None:
            params["from"] = date_from.astimezone(UTC).date().isoformat()
        if date_to is not None:
            params["to"] = date_to.astimezone(UTC).date().isoformat()
        rows = self._news_json(endpoint, params=params)
        if not isinstance(rows, list):
            raise NewsIntegrationError(
                "Unexpected FMP news payload.", context={"endpoint": endpoint}
            )
        retrieved_at = datetime.now(tz=UTC)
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
                    retrieved_at=retrieved_at,
                    summary=str(row.get("text", "")),
                    raw_symbols=[str(sym).upper()] if sym else [],
                    raw_category=market,
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        _ = symbols
        return [_to_news_item(a) for a in self.fetch_latest(limit=limit)]


class OfficialRSSNewsAdapter(_BaseNewsHTTPAdapter):
    """Parser for official Central Bank (Fed, ECB, BoE) and Regulatory (SEC) RSS/Atom XML feeds."""

    provider_name = "official_rss"

    OFFICIAL_FEEDS: ClassVar[dict[str, tuple[str, str]]] = {
        "fed_press": ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
        "fed_monetary": (
            "Federal Reserve",
            "https://www.federalreserve.gov/feeds/press_monetary.xml",
        ),
        "ecb_press": ("European Central Bank", "https://www.ecb.europa.eu/rss/press.xml"),
        "boe_news": ("Bank of England", "https://www.bankofengland.co.uk/rss/news"),
        "sec_press": ("U.S. SEC", "https://www.sec.gov/news/pressreleases.rss"),
        "sec_filings": (
            "U.S. SEC",
            "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&CIK=&type=&company=&dateb=&owner=include&start=0&count=40&output=atom",
        ),
    }

    def __init__(
        self,
        *,
        user_agent: str = "TradeMindAI/0.1.0 (contact@trademind.local)",
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        min_interval_seconds: float = 0.1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._user_agent = user_agent
        self._rss_max_retries = max_retries
        self._rss_backoff_seconds = backoff_seconds
        super().__init__(
            base_url="https://www.federalreserve.gov",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            min_request_interval_seconds=min_interval_seconds,
            transport=transport,
        )

    def _default_headers(self) -> dict[str, str]:
        return {
            "User-Agent": self._user_agent,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
        }

    def _fetch_xml_text(self, url: str) -> str:
        import time

        last_exc: Exception | None = None
        for attempt in range(self._rss_max_retries + 1):
            self._throttle()
            try:
                resp = self._client.get(url)
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self._rss_max_retries:
                    time.sleep(self._rss_backoff_seconds * (2**attempt))
                    continue
                raise NewsIntegrationError(
                    "Failed to fetch RSS/Atom feed.", context={"url": url}
                ) from exc

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self._rss_max_retries:
                    time.sleep(self._rss_backoff_seconds * (2**attempt))
                    continue
                raise NewsIntegrationError(
                    f"RSS/Atom feed returned HTTP {resp.status_code}.",
                    context={"url": url, "status_code": resp.status_code},
                )
            if resp.status_code >= 400:
                raise NewsIntegrationError(
                    f"RSS/Atom feed returned HTTP {resp.status_code}.",
                    context={"url": url, "status_code": resp.status_code},
                )
            return resp.text
        raise NewsIntegrationError(
            "Failed to fetch RSS/Atom feed after retries.", context={"url": url}
        ) from last_exc

    @staticmethod
    def _parse_feed_datetime(raw: str, fallback: datetime) -> tuple[datetime, bool]:
        cleaned = raw.strip()
        if not cleaned:
            return fallback, True
        try:
            return parsedate_to_datetime(cleaned).astimezone(UTC), False
        except (ValueError, TypeError):
            pass
        try:
            return normalize_timestamp(cleaned), False
        except (ValueError, TypeError, MarketDataError):
            return fallback, True

    def fetch_feed(
        self,
        feed_key_or_url: str,
        *,
        publisher_override: str | None = None,
        limit: int = 20,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RawNewsArticle]:
        """Fetch and parse an official RSS 2.0 or Atom XML feed."""
        if feed_key_or_url in self.OFFICIAL_FEEDS:
            publisher, url = self.OFFICIAL_FEEDS[feed_key_or_url]
        else:
            publisher = publisher_override or "Official RSS"
            url = feed_key_or_url

        xml_text = self._fetch_xml_text(url)
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            raise NewsIntegrationError(
                "Invalid XML in RSS/Atom feed.", context={"url": url}
            ) from exc

        retrieved_at = datetime.now(tz=UTC)
        articles: list[RawNewsArticle] = []

        # Support RSS 2.0 <item> and Atom <entry> (namespaced or unnamespaced)
        rss_items = root.findall(".//item")
        atom_entries = root.findall(".//{http://www.w3.org/2005/Atom}entry") or root.findall(
            ".//entry"
        )

        for item in rss_items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            desc = (item.findtext("description") or "").strip()
            if not title or not link:
                continue
            pub_dt, ts_missing = self._parse_feed_datetime(pub_raw, retrieved_at)
            if date_from and pub_dt < date_from.astimezone(UTC):
                continue
            if date_to and pub_dt > date_to.astimezone(UTC):
                continue
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=link,
                    headline=title,
                    publisher=publisher,
                    url=link,
                    published_at=pub_dt,
                    retrieved_at=retrieved_at,
                    summary=desc,
                    raw_category="official_regulatory",
                    timestamp_missing=ts_missing,
                )
            )
            if len(articles) >= limit:
                return articles

        atom_ns = "{http://www.w3.org/2005/Atom}"
        for entry in atom_entries:
            title = (entry.findtext(f"{atom_ns}title") or entry.findtext("title") or "").strip()
            link_el = entry.find(f"{atom_ns}link")
            if link_el is None:
                link_el = entry.find("link")
            link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
            pub_raw = (
                entry.findtext(f"{atom_ns}updated")
                or entry.findtext(f"{atom_ns}published")
                or entry.findtext("updated")
                or entry.findtext("published")
                or ""
            ).strip()
            desc = (
                entry.findtext(f"{atom_ns}summary")
                or entry.findtext(f"{atom_ns}content")
                or entry.findtext("summary")
                or ""
            ).strip()
            if not title or not link:
                continue
            pub_dt, ts_missing = self._parse_feed_datetime(pub_raw, retrieved_at)
            if date_from and pub_dt < date_from.astimezone(UTC):
                continue
            if date_to and pub_dt > date_to.astimezone(UTC):
                continue
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=link,
                    headline=title,
                    publisher=publisher,
                    url=link,
                    published_at=pub_dt,
                    retrieved_at=retrieved_at,
                    summary=desc,
                    raw_category="official_regulatory",
                    timestamp_missing=ts_missing,
                )
            )
            if len(articles) >= limit:
                break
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
        self,
        *,
        tickers: list[str] | None = None,
        limit: int = 20,
        page: int = 1,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[RawNewsArticle]:
        """Fetch ticker news (tickers=AAPL,MSFT) or general market news (section=general)."""
        params: dict[str, Any] = {
            "items": min(max(limit, 1), 100),
            "page": max(page, 1),
            "token": self._api_key,
        }
        if tickers:
            params["tickers"] = ",".join(t.strip().upper() for t in tickers if t.strip())
        else:
            params["section"] = "general"
        if date_from is not None and date_to is not None:
            params["date"] = (
                f"{date_from.astimezone(UTC).strftime('%m%d%Y')}-"
                f"{date_to.astimezone(UTC).strftime('%m%d%Y')}"
            )

        payload = self._news_json("", params=params)
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(rows, list):
            raise NewsIntegrationError("Unexpected MarketNewsAPI response payload.")

        retrieved_at = datetime.now(tz=UTC)
        articles: list[RawNewsArticle] = []
        for row in rows[:limit]:
            raw_date = str(row.get("date", ""))
            ts_missing = not bool(raw_date.strip())
            try:
                pub_dt = (
                    parsedate_to_datetime(raw_date).astimezone(UTC) if raw_date else retrieved_at
                )
            except (ValueError, TypeError):
                pub_dt = normalize_timestamp(raw_date) if raw_date else retrieved_at
            raw_syms = [str(t).upper() for t in row.get("tickers", [])]
            articles.append(
                RawNewsArticle(
                    provider=self.provider_name,
                    external_id=str(row.get("news_url", row.get("title", ""))),
                    headline=str(row.get("title", "")),
                    publisher=str(row.get("source_name", "MarketNewsAPI")),
                    url=str(row.get("news_url", "")),
                    published_at=pub_dt,
                    retrieved_at=retrieved_at,
                    summary=str(row.get("text", "")),
                    raw_symbols=raw_syms,
                    raw_category="stocks",
                    timestamp_missing=ts_missing,
                )
            )
        return articles

    def fetch_news(self, symbols: list[str] | None = None, limit: int = 20) -> list[NewsItem]:
        articles = self.fetch_ticker_or_general_news(tickers=symbols, limit=limit)
        return [_to_news_item(a) for a in articles]
