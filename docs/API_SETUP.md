# API Setup Guide

TradeMind AI works **without any API keys** for Layer 1 Knowledge, indicator math,
backtesting, and paper trading. Configure keys in `.env` only for the external
providers you use.

## Provider Registration & Environment Variables

| Provider | Category | Required? | Registration / Docs | Env Variables |
| :--- | :--- | :--- | :--- | :--- |
| **Binance** | Crypto Spot/Futures | Optional (public endpoints free) | https://developers.binance.com/ | `TRADEMIND_MARKET_DATA__PROVIDER=binance` |
| **CoinGecko** | Crypto Markets/Dominance | Optional (Demo key free) | https://www.coingecko.com/en/api/pricing | `TRADEMIND_MARKET_DATA__PROVIDER=coingecko`, `TRADEMIND_MARKET_DATA__API_KEY` |
| **Alpha Vantage** | Stocks, FX, Commodities | Optional (25 req/day free) | https://www.alphavantage.co/support/#api-key | `TRADEMIND_MARKET_DATA__PROVIDER=alphavantage`, `TRADEMIND_MARKET_DATA__API_KEY` |
| **Finnhub** | Stocks, News, Calendar | Optional (60 req/min free) | https://finnhub.io/register | `TRADEMIND_MARKET_DATA__API_KEY`, `TRADEMIND_NEWS__API_KEY`, `TRADEMIND_CALENDAR__API_KEY` |
| **Financial Modeling Prep** | Stocks, News, Calendar | Optional (limited free tier) | https://site.financialmodelingprep.com/developer/docs | `TRADEMIND_MARKET_DATA__API_KEY`, `TRADEMIND_NEWS__API_KEY`, `TRADEMIND_CALENDAR__API_KEY` |
| **NewsAPI** | Financial News | Optional (100 req/day, 24h delay free) | https://newsapi.org/register | `TRADEMIND_NEWS__PROVIDER=newsapi`, `TRADEMIND_NEWS__API_KEY` |
| **MarketNewsAPI** | Stock Ticker News | Optional | https://stocknewsapi.com/ | `TRADEMIND_NEWS__PROVIDER=marketnewsapi`, `TRADEMIND_NEWS__API_KEY` |
| **Official RSS (Fed/ECB/SEC)** | Central Bank & Regulatory | Free (no key) | `official_rss` | `TRADEMIND_NEWS__PROVIDER=official_rss` |
| **Federal Reserve FRED** | Macro Series | Optional (free 32-char key) | https://fred.stlouisfed.org/docs/api/api_key.html | `TRADEMIND_CALENDAR__PROVIDER=fred`, `TRADEMIND_CALENDAR__API_KEY` |
| **Trading Economics** | Economic Calendar | Optional (paid) | https://developer.tradingeconomics.com/ | `TRADEMIND_CALENDAR__PROVIDER=tradingeconomics`, `TRADEMIND_CALENDAR__API_KEY` |

See [docs/INTEGRATIONS.md](INTEGRATIONS.md) for rate limits, free-tier restrictions, and verification status.
