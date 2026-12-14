# Changelog

All notable changes to TradeMind AI will be documented in this file.

## [0.3.0] — 2026-12-14 (Phase 14: Operational Readiness, Skill Integration, Approval & Sandbox)

### Added
- **Phase 14.1 Multi-Market Readiness**: `MarketProfile` & `MARKET_PROFILES`, `detect_market_session`, `is_expected_market_gap` (preventing false weekend-gap penalties), `resolve_conversational_request`, `evaluate_market_readiness`, `analyze` CLI command, and market/volume-aware strategy compatibility.
- **Phase 14.2 Conversational AI Skill Integration**: `parse_conversational_intent`, 11-section `SkillAnalysisResponse`, expanded `TradeMindMCPTools` (`evaluate_strategies_and_signal`, `get_paper_portfolio`, `get_performance_summary`, `execute_paper_signal`), `skill` CLI command, and `docs/SKILL_INTEGRATION_GUIDE.md`.
- **Phase 14.3 Manual Signal Review & Approval Workflow**: `ApprovalWorkflowStore`, `ReviewLifecycleState` (`ANALYZED`..`EXECUTED`/`FAILED`/`EXPIRED`/`CANCELLED`/`INVALIDATED`), `order_params_hash` tampering guard, pre-execution safety revalidation, and `docs/APPROVAL_WORKFLOW_GUIDE.md`.
- **Phase 14.4 Broker & Exchange Sandbox Integration**: Standardized `connect()`, `get_account()`, `get_balance()`, `get_market_status()` on `AlpacaBrokerAdapter` & `CCXTBrokerAdapter`, `SandboxExecutionCoordinator` (`data/sandbox_orders.json`), `.env.example` sandbox settings, and `docs/SANDBOX_INTEGRATION_GUIDE.md`.
- **Phase 14.5 Final Release Audit**: `docs/FINAL_RELEASE_REPORT.md` with full verification evidence.

## [0.2.0] — 2026-12-13 (Phase 13)

### Added
- **Provider Capabilities & Data Normalization**: `ProviderCapabilities`, `MarketDataNormalizer`, `NormalizedCandle`, and `DataQualityTier` (`FRESH_VERIFIED`, `FRESH_PARTIAL`, `STALE`, `MISSING`, `INVALID`).
- **Enhanced Paper Trading & Persistence**: Limit/stop order simulation, order cancellation, partial fills, position reduction, duplicate signal protection, and JSON state persistence (`save_state` / `load_state`).
- **Signal Tracking & Performance Analytics**: `SignalTracker` (chronological MFE/MAE, `AMBIGUOUS_SL_TP` conservative tie-breaker, JSON persistence) and `PerformanceAnalyticsEngine` (reproducible metrics separated by backtest/paper/live with small-sample caveats).
- **Automated Monitor & CLI**: `PaperTradingMonitorRunner` and `python -m trademind` (`doctor`, `paper`, `performance`).
- **Live Public Endpoint Verification**: `BinanceAdapter`, `CoinGeckoAdapter`, and `OfficialRSSNewsAdapter` verified live via `trademind doctor` and opt-in `tests/integration/test_live_providers.py`.

## [0.1.1] — 2026-12-13

### Fixed
- **Pytest Discovery**: Added `"."` to `pythonpath` in `pyproject.toml` so standard `pytest -q` from the repository root resolves `scripts.install_skill` without manual `PYTHONPATH`.
- **Environment Variable Documentation**: Updated `SKILL.md` to use the actual `TRADEMIND_EXECUTION__MODE=live` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=true` nested delimiter format, with automated tests in `tests/unit/test_config.py`.
- **Live SELL & Short-Selling Validation**: Strengthened `AuthorizedLiveExecutor` with `BrokerCapabilities`, long-reduction vs. short-opening distinction, short margin/collateral checks, post-trade symbol exposure caps, and `UNCERTAIN` audit logging on broker failures.
- **Binance Futures HTTP Reliability**: Routed `BinanceAdapter.fetch_futures_metrics` through `BaseMarketDataAdapter._request_json` for shared throttling, `418`/`429`/`5xx` retries, timeout handling, and response validation.

### Added
- `docs/ENGINEERING_FIX_REPORT.md`, `docs/VERIFICATION_MATRIX.md`, `docs/SECURITY_REVIEW.md`, and `tests/unit/test_live_sell_and_binance_futures.py`.

## [0.1.0] — 2026-12-13

### Added
- **Layer 1 (Knowledge Skill)**: Universal `SKILL.md` compliant with `agentskills.io`, 25 researched trading knowledge modules (`knowledge/01_*.md`–`25_*.md`), 3 deterministic rulebooks (`rules/`), `FileSystemKnowledgeRepository`, and `scripts/install_skill.py` (including `--package-zip` for Claude.ai).
- **Layer 2 (Intelligence Engine)**:
  - Multi-market data adapters: `BinanceAdapter`, `CoinGeckoAdapter`, `AlphaVantageAdapter`, `FinnhubAdapter`, `FMPAdapter`, plus `TTLCache`, `MarketDataRegistry`, and FX/crypto/commodity analytics.
  - Technical analysis engine: 16 indicators (`SMA`, `EMA`, `RSI`, `MACD`, `Bollinger Bands`, `ATR`, `ADX`, `Stochastic`, `Supertrend`, `VWAP`, `OBV`, `MFI`, `CCI`, `ROC`, `Ichimoku`, `Parabolic SAR`), Price Action, rule-based SMC, Volume/Order Flow, and Multi-Timeframe Analysis with look-ahead bias prevention.
  - News & Economic Calendar: `FinnhubNewsAdapter`, `NewsAPIAdapter`, `FMPNewsAdapter`, `MarketNewsAPIAdapter`, `OfficialRSSNewsAdapter` (Fed/ECB/SEC), `FinnhubCalendarAdapter`, `FMPCalendarAdapter`, `TradingEconomicsCalendarAdapter`, `FREDAdapter`, 14-step `NewsProcessor` with prompt-injection sanitization, and briefing generators.
  - Strategy & Signal Engine: `STRATEGY_CATALOG`, `StrategyEvaluationEngine`, 18-step `CentralIntelligenceEngine`, `RiskManagementEngine`, `TradeSignalGenerator` (22-field JSON + Markdown signals), and optional read-only `TradeMindMCPTools` / `FastMCP` server.
- **Layer 3 (Execution Layer)**:
  - Causal `BacktestEngine`, 12 performance metrics, and `run_walk_forward` OOS testing.
  - `PaperTradingEngine` (simulated balance, SL/TP, fees/slippage, portfolio report).
  - `TradeMonitorService` (SL/TP/invalidation/daily-loss alerts).
  - `AlpacaBrokerAdapter`, `CCXTBrokerAdapter`, and 10-point `AuthorizedLiveExecutor` (read-only and paper by default).
