# Real API Verification Report

Verified via `python -m trademind doctor` on **2026-12-13**:

| Provider | Status | Verification Method | Notes |
| :--- | :--- | :--- | :--- |
| **Binance** (`binance`) | **CONNECTED** | Live `GET /api/v3/ping` & `klines` | Public crypto endpoints work without API key |
| **CoinGecko** (`coingecko`) | **CONNECTED** | Live `GET /api/v3/ping` | Public ping works without API key |
| **Official RSS** (`official_rss`) | **CONNECTED** | Live Federal Reserve `press_monetary.xml` | Public RSS XML feed works without API key |
| **Alpha Vantage, Finnhub, FMP, NewsAPI, MarketNewsAPI, FRED, Trading Economics** | **NOT_CONFIGURED** | Config check | Require user-supplied API keys in `.env` |
| **Alpaca / CCXT Brokers** | **NOT_TESTED** (live) | Mock-tested only | Paper/sandbox keys required for live verification |
