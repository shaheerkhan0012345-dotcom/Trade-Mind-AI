# Required Fixes & Prioritized Backlog

## Completed Fixes (Audits & Phase 11)
- [x] **Look-ahead leak in `CentralIntelligenceEngine.run`**: Switched `last_close` and news correlation input from raw `ltf_bars` to `prepare_closed_bars(...)`.
- [x] **Backtest mark-to-market equity**: Updated `BacktestEngine.run` `equity_curve` to include unrealized PnL on open positions.
- [x] **Paper trading short-sale collateral check**: Enforced `(notional + fee) <= self.cash_balance` for both `BUY` and `SELL`.
- [x] **`IntegrationManager` custom `base_url` forwarding**: Passed `cfg.base_url` to market-data adapters when configured.
- [x] **Pytest discovery from repository root**: Added `"."` to `pythonpath` in `pyproject.toml` so `pytest -q` resolves `scripts.install_skill`.
- [x] **Environment-variable consistency**: Updated `SKILL.md` to `TRADEMIND_EXECUTION__MODE=live` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=true`.
- [x] **Live SELL/short validation**: Added `BrokerCapabilities`, long-reduction vs. short-opening checks, short margin checks, and `UNCERTAIN` audit logging.
- [x] **Unify Binance Futures HTTP infrastructure**: Routed `BinanceAdapter.fetch_futures_metrics` through `BaseMarketDataAdapter._request_json` for shared throttling, retries, and validation.

## Remaining Work (Before Any Live Use)
1. **High — Live Sandbox Integration Tests**: Run an opt-in integration suite against real Binance Testnet, Alpaca Paper, CoinGecko Demo, and Fed/ECB/SEC RSS feeds using real test credentials.
2. **Medium — Test `FastMCP` Server with `.[mcp]` Installed**: Install `mcp>=1.0` in a CI job and verify `create_mcp_server()` tool registration end-to-end.
3. **Low — Remove `chikou` from `ichimoku()` or Guard Causally**: Either shift `chikou` backward safely or omit it from causal indicator dictionaries.
4. **Low — Intraday Equity/FX OHLCV Support**: Add `TIME_SERIES_INTRADAY` / `FX_INTRADAY` support in `AlphaVantageAdapter` and `FMPAdapter`.
