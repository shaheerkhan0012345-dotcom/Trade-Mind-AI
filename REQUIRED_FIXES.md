# Required Fixes & Prioritized Backlog

## Completed Fixes (Phases 11–20 Review)
- [x] **Look-ahead leak in `CentralIntelligenceEngine.run`**: Filtered `ltf_bars` via `prepare_closed_bars` before reading close prices.
- [x] **Backtest mark-to-market equity**: Updated `BacktestEngine.run` `equity_curve` to include unrealized PnL.
- [x] **Paper trading short-sale collateral check**: Enforced `(notional + fee) <= cash_balance` for both `BUY` and `SELL`.
- [x] **`IntegrationManager` custom `base_url` forwarding**: Passed `base_url=cfg.base_url` to adapters.
- [x] **`sr_reaction` & `liquidity_sweep_reversal` field mapping**: Updated `AdvancedStrategyEngine` in `regime_intelligence.py` to read `support_zones`/`resistance_zones`, `reactions_count`, `zone_type`, `sweep_events`, `reclaimed_level`, `kind`, and `price_level` from `LiquiditySRReport`.
- [x] **`AdvancedMarketStructureAnalyzer` EMA lookup**: Added `ema_12`/`ema_26` fallback alongside `ema_20`/`ema_50`.
- [x] **`MCPServer` (`mcp>=2.0`) compatibility & real runtime verification**: Updated `src/trademind/mcp/server.py` and `src/trademind/core/runtime.py`, installed `mcp>=1.0` in `.venv`, and verified via `tests/integration/test_mcp_runtime_live.py`.
- [x] **Atomic persistence, SHA-256 backups & secret redaction**: Implemented `src/trademind/core/persistence.py` and `src/trademind/core/security.py`.

## Remaining Work (Before Any Live Use)
1. **High — Live Sandbox Integration Tests**: Run `TRADEMIND_RUN_LIVE_TESTS=1 pytest tests/integration/test_live_providers.py tests/integration/test_phase17_6_sandbox_e2e.py` with valid Binance Testnet / Alpaca Paper credentials.
2. **Medium — Manual Claude Host Verification**: Upload `dist/trademind-ai-skill-0.1.0.zip` in Claude.ai or connect `trademind.mcp.server` in Claude Desktop and confirm interactive tool calls.
3. **Low — Intraday FX/Equity OHLCV in AlphaVantage/FMP**: Add intraday endpoints if sub-daily AlphaVantage/FMP bars are required.
