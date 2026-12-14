# External API & Data Integration Guide

TradeMind AI separates **read-only research credentials** (`TRADEMIND_MARKET_DATA__*`,
`TRADEMIND_NEWS__*`, `TRADEMIND_CALENDAR__*`) from **live execution credentials**
(`TRADEMIND_EXECUTION__BROKER_API_KEY`). Never reuse trading/withdrawal keys for
Layer 2 research.

---

## Provider Matrix, Costs & Verification Status

| Provider | Domain | Auth Method | Free Tier / Cost & Rate Limits | Verification Status |
| :--- | :--- | :--- | :--- | :--- |
| **Binance** (`BinanceAdapter`) | Crypto Spot & USDS-M Futures | Public market endpoints (optional `X-MBX-APIKEY`) | Free public market data; 6,000 weight/min IP (`429`/`418` enforced) | **Live-verified** (`trademind doctor` + `test_live_providers.py`) |
| **CoinGecko** (`CoinGeckoAdapter`) | Crypto Markets, Dominance, OHLC | `x-cg-demo-api-key` or `x-cg-pro-api-key` (public `/ping` free) | Free Demo key (rate-limited); Pro plans paid | **Live-verified** (`/ping` via `trademind doctor`); markets mock-tested |
| **Alpha Vantage** (`AlphaVantageAdapter`) | Equities, FX, Fundamentals, Commodities | `apikey` query param | Free tier (25 req/day); paid plans for higher limits | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **Finnhub** (`FinnhubAdapter`, `FinnhubNewsAdapter`, `FinnhubCalendarAdapter`) | Equities, Quotes, News, Economic Calendar | `X-Finnhub-Token` header | Free tier (60 req/min, 30/sec burst); Economic Calendar requires paid tier | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **Financial Modeling Prep** (`FMPAdapter`, `FMPNewsAdapter`, `FMPCalendarAdapter`) | Equities, Crypto/FX News, Commodities, Calendar | `apikey` header | Free tier limited; paid plans for full `/stable/` coverage | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **NewsAPI** (`NewsAPIAdapter`) | Global Financial & General News | `X-Api-Key` header | Developer free tier: 100 req/day, **24-hour delay**, dev-only | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **MarketNewsAPI** (`MarketNewsAPIAdapter`) | Stock Ticker & General Market News | `token` query param | Free trial / paid tiers (`stocknewsapi.com`) | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **Official RSS** (`OfficialRSSNewsAdapter`) | Federal Reserve, ECB, U.S. SEC Press Releases | None (`User-Agent` header required for SEC) | Free official public XML feeds | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **Trading Economics** (`TradingEconomicsCalendarAdapter`) | Global Economic Calendar | `Authorization` header | Paid API key (`developer.tradingeconomics.com`) | Mock-tested (`httpx.MockTransport`); not live-tested here |
| **Federal Reserve FRED** (`FREDAdapter`) | US Macro Series (`FEDFUNDS`, `CPIAUCSL`, `DGS10`, `UNRATE`) | `api_key` query param (32-char) | Free API key (`fred.stlouisfed.org`) | Mock-tested (`httpx.MockTransport`); not live-tested here |

---

## Security & Operational Guarantees

1. **No Secret Leakage**: All API keys are stored as `pydantic.SecretStr` and masked by `SecretRedactionFilter` in logs.
2. **Explicit Freshness**: Cached responses from `TTLCache` are explicitly marked `DataFreshness.CACHED` (`is_delayed=True`) and are never labeled `REAL_TIME`.
3. **Read-Only MCP Server**: Install optional MCP support via `pip install -e ".[mcp]"` and run `python -m trademind.mcp.server`. Only read-only research tools (`get_market_price`, `get_historical_candles`, `get_market_overview`, `search_financial_news`, `get_economic_calendar`, `get_asset_information`, `calculate_indicators`, `analyze_market`) are exposed.


## News & Economic Calendar Providers (Phase 13.2)

| Provider | Adapter | Auth Required | Supported Features |
|---|---|---|---|
| Official RSS/Atom | `OfficialRSSNewsAdapter` | No (public) | Fed (`fed_press`, `fed_monetary`), ECB (`ecb_press`), BoE (`boe_news`), SEC (`sec_press`, `sec_filings` Atom) with retry/backoff |
| Finnhub News | `FinnhubNewsAdapter` | `TRADEMIND_NEWS__FINNHUB_API_KEY` | Market news (`/news`) and company news (`/company-news`) with date filters |
| NewsAPI | `NewsAPIAdapter` | `TRADEMIND_NEWS__NEWSAPI_API_KEY` | `/v2/everything` with `page`, `language`, `from`/`to` (developer tier marked `is_delayed=True`) |
| FMP News | `FMPNewsAdapter` | `TRADEMIND_NEWS__FMP_API_KEY` | Crypto/Forex latest news with `page` and `from`/`to` |
| MarketNewsAPI | `MarketNewsAPIAdapter` | `TRADEMIND_NEWS__MARKETNEWSAPI_API_KEY` | Ticker/general news with `page` and `date` range |
| Finnhub Calendar | `FinnhubCalendarAdapter` | `TRADEMIND_CALENDAR__FINNHUB_API_KEY` | Economic calendar events |
| FMP Calendar | `FMPCalendarAdapter` | `TRADEMIND_CALENDAR__FMP_API_KEY` | Economic calendar events |
| Trading Economics | `TradingEconomicsCalendarAdapter` | `TRADEMIND_CALENDAR__TRADINGECONOMICS_API_KEY` | Global economic calendar |
| FRED | `FREDAdapter` | `TRADEMIND_CALENDAR__FRED_API_KEY` | Official US macro series (`FEDFUNDS`, `CPIAUCSL`, `UNRATE`, `PAYEMS`, `DGS10`, `PCEPI`) |

### Persistent Storage & Diagnostics

- `NewsStore` (`data/news_store.json`) and `CalendarStore` (`data/calendar_store.json`) persist normalized items with duplicate prevention and query filters.
- Run `python -m trademind news --feed fed_monetary --limit 5` to fetch and normalize live public Fed monetary policy RSS items.
