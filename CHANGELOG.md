# Changelog

All notable changes to TradeMind AI will be documented in this file.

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
