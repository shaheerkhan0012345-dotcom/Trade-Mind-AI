# Known Issues & Limitations — TradeMind AI

1. **No Live API Verification**: All external market-data, news, calendar, and broker adapters (`Binance`, `CoinGecko`, `Alpha Vantage`, `Finnhub`, `FMP`, `NewsAPI`, `MarketNewsAPI`, `Trading Economics`, `FRED`, `Official RSS`, `Alpaca`, `CCXT`) have only been tested against deterministic mock transports, not live endpoints.
2. **Ichimoku `chikou` Plotting Convention**: In `ichimoku()`, `chikou[i]` stores `bars[i + kijun_period].close` (standard backward chart shift). Callers must not use `chikou[i]` as a causal feature at bar `i` (note: `IndicatorEngine` omits `chikou`).
3. **Optional `mcp` Runtime Untested**: `src/trademind/mcp/server.py` (`create_mcp_server`) is gated behind the optional `.[mcp]` extra (`mcp>=1.0`), which is not installed in the base dev environment.
4. **FastAPI Service Not Yet Built**: `trademind.api` (Phase 5) is listed in `DEVELOPMENT_ROADMAP.md` and `pyproject.toml` extras, but no API server code exists yet.
5. **Sub-Daily FX/Equity Provider Coverage**: `AlphaVantageAdapter.fetch_ohlcv` and `FMPAdapter.fetch_ohlcv` currently implement `D1` daily bars only.
6. **Live Execution Not Live-Tested**: `AuthorizedLiveExecutor` is verified only against mock brokers and remains disabled by default; its pre-trade margin checks are conservative guardrails and do not replace broker-specific Reg-T or borrow-availability rules.
