# Known Issues & Limitations — TradeMind AI

1. **Key-Gated Live API & Sandbox Verification Pending**: Key-gated market-data, news, calendar, and sandbox broker adapters (`Alpha Vantage`, `Finnhub`, `FMP`, `NewsAPI`, `MarketNewsAPI`, `Trading Economics`, `FRED`, `Alpaca`, `Binance Spot Testnet`, `CCXT`) are **Mock-tested**; live suites (`test_live_providers.py`, `test_phase17_6_sandbox_e2e.py`) skip unless `TRADEMIND_RUN_LIVE_TESTS=1` and valid test credentials are supplied.
2. **Claude.ai UI Upload Not Automated**: Local ZIP packaging, schema checks, and `MCPServer` runtime registration/invocation are verified locally, but interactive upload inside Claude.ai / Claude Desktop UI must be verified manually in the user's Claude host.
3. **Sub-Daily FX/Equity Provider Coverage**: `AlphaVantageAdapter.fetch_ohlcv` and `FMPAdapter.fetch_ohlcv` implement `D1` daily bars only; `MARKET_PROFILES` restricts `forex`, `equity`, and `index` to `1h`–`1w` (`commodity` to `1d`, `1w`), and flags `index` as `directly_tradable=False`.
4. **OHLCV Analytical Approximations**: Liquidity levels, sweeps, order blocks, and backtest spread/slippage are derived from OHLCV candles without live order-book depth or historical bid/ask quotes.
5. **FastAPI Service Not Implemented**: `trademind.api` is listed as an optional extra in `pyproject.toml`, but no HTTP API server is implemented.
6. **Live Execution Disabled by Default**: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` are enforced by default; live trading is not cleared for real capital.
