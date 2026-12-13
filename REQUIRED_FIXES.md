# Required Fixes & Prioritized Backlog

## Fixed During This Audit
- [x] **Look-ahead leak in `CentralIntelligenceEngine.run`**: Switched `last_close` and news correlation input from raw `ltf_bars` to `prepare_closed_bars(...)`.
- [x] **Backtest mark-to-market equity**: Updated `BacktestEngine.run` `equity_curve` to include unrealized PnL on open positions.
- [x] **Paper trading short-sale collateral check**: Enforced `(notional + fee) <= self.cash_balance` for both `BUY` and `SELL`.
- [x] **`IntegrationManager` custom `base_url` forwarding**: Passed `cfg.base_url` to market-data adapters when configured.

## Remaining Recommended Fixes (Before Any Live Use)
1. **High — Live Sandbox Integration Tests**: Run an opt-in integration suite against real Binance Testnet, Alpaca Paper, CoinGecko Demo, and Fed/ECB/SEC RSS feeds using temporary test credentials.
2. **Medium — Unify Futures HTTP Helper**: Route `BinanceAdapter.fetch_futures_metrics` through a shared retry/throttle HTTP helper so `/fapi/v1/*` gets `429`/`5xx` backoff.
3. **Medium — Test `FastMCP` Server with `.[mcp]` Installed**: Install `mcp>=1.0` in a CI job and verify `create_mcp_server()` tool registration end-to-end.
4. **Low — Remove `chikou` from `ichimoku()` or Guard Causally**: Either shift `chikou` backward safely or omit it from causal indicator dictionaries.
5. **Low — Intraday Equity/FX OHLCV Support**: Add `TIME_SERIES_INTRADAY` / `FX_INTRADAY` support in `AlphaVantageAdapter` and `FMPAdapter`.
