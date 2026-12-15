# TradeMind AI v0.1.0 — Final Release & Handover Documentation

## 1. What TradeMind AI Does
TradeMind AI is a portable, three-layer AI trading intelligence skill and Python analysis/research runtime. It combines a structured 25-module trading knowledge base with deterministic technical analysis, market-structure/liquidity/price-action engines, multi-timeframe confluence scoring, strategy selection, risk-governed signal generation (`BUY`, `SELL`, or `NO_TRADE`), manual signal approval workflows, paper/sandbox execution gates, and historical backtesting/walk-forward research.

> **Important Disclaimer**: TradeMind AI is an analytical and simulation tool. It does **not** guarantee profitable signals and is **not** authorized for live-money trading by default.

---

## 2. Architecture
1. **Layer 1 — Portable AI Skill (`SKILL.md`, `knowledge/`, `rules/`, `references/`, `assets/`)**: Agent Skills-compliant Markdown instructions and 25 progressive-disclosure trading knowledge modules.
2. **Layer 2 — Python Intelligence Engine (`src/trademind/intelligence/`)**: Market-data normalization, news/RSS & economic calendar ingestion, technical indicators, market structure (`AdvancedMarketStructureAnalyzer`), liquidity/S&R (`LiquiditySRAnalyzer`), contextual price action (`AdvancedPriceActionAnalyzer`), multi-timeframe confluence (`MultiTimeframeConfluenceEngine`), regime/strategy engine (`AdvancedStrategyEngine`), and unified 14-stage signal pipeline (`UnifiedIntelligencePipeline`).
3. **Layer 3 — Execution & Research Layer (`src/trademind/execution/`)**: Paper trading (`PaperTradingEngine`), manual approval lifecycle (`ApprovalWorkflowStore`), fail-closed `ExecutionGate`, sandbox broker adapters (`AlpacaBrokerAdapter`, `BinanceSpotTestnetAdapter`, `CCXTBrokerAdapter`), monitoring scheduler, and Phase 19 historical backtesting, execution simulation, analytics, walk-forward validation, and research optimization.
4. **Tool Interface (`src/trademind/mcp/`, `SkillEngineInterface`, CLI)**: 28 allowlisted `TradeMindToolInterface` tools, `FastMCP` server (`trademind.mcp.server`), `SkillEngineInterface`, and `python -m trademind` CLI.

---

## 3. Supported Markets (`MARKET_PROFILES`)
- **Crypto**: `1m`–`1w`, 24/7 continuous, reliable exchange volume by default.
- **Forex**: `1h`, `4h`, `1d`, `1w`, weekend closures expected, tick volume unreliable by default.
- **Stocks (`equity`)**: `1h`, `4h`, `1d`, `1w`, exchange sessions, exchange volume.
- **Indices (`index`)**: `1h`, `4h`, `1d`, `1w`, volume unreliable by default, flagged `directly_tradable=False` (cash index reference series).
- **Commodities (`commodity`)**: `1d`, `1w`, contract multipliers configurable via `InstrumentConstraints`.

---

## 4. Verified & Optional Providers
- **Public / No-Key Market & News Adapters**: Binance public market data, CoinGecko public endpoints, official financial/central-bank RSS feeds (live connectivity requires `TRADEMIND_RUN_LIVE_TESTS=1` and network access).
- **API-Key Optional Providers**: Finnhub, Alpha Vantage, Financial Modeling Prep, NewsAPI, MarketNewsAPI, FRED, Trading Economics, Alpaca Paper (`https://paper-api.alpaca.markets`), Binance Spot Testnet. Unconfigured providers are reported as `NOT_CONFIGURED`.

---

## 5. Analytical & Signal-Generation Workflow
- `UnifiedIntelligencePipeline.run()` executes up to 14 stages: market-data validation -> regime detection -> trend -> market structure -> BOS/CHoCH -> liquidity -> S&R -> candlestick/price action -> FVGs -> MTF alignment -> strategy evaluation -> confluence scoring -> R:R validation -> `BUY`/`SELL`/`NO_TRADE` + `ExplainableDecisionBreakdown` + `ReproducibilitySnapshot`.
- `NO_TRADE` is emitted whenever data is stale, timeframes conflict, volatility/structure is unstable, or R:R fails policy minimums—never inventing entry, stop, or target values.

---

## 6. Approval & Execution Safeguards
- Defaults enforced in `ExecutionSettings`: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`.
- `ApprovalWorkflowStore` requires explicit approval referencing the exact `signal_id` and `proposed_order` SHA-256 hash; expired, rejected, tampered, `NO_TRADE`, or already-executed proposals are blocked by `ExecutionGate`.
- `validate_alpaca_endpoint()` rejects live production endpoints (`https://api.alpaca.markets`) when `paper=True`.

---

## 7. Backtesting & Research Capabilities
- `HistoricalDataEngine` (CSV/JSON & adapter loading, UTC normalization, gap/duplicate/incomplete filtering), `HistoricalBacktestRunner` (causal next-bar-open & `LIMIT`/`STOP`/`STOP_LIMIT` fills, `FeeSchedule`, `SlippageConfig`, `FinancingConfig`, conservative SL-first on ambiguous bars), `PerformanceAnalyticsEngine`, `WalkForwardValidator` (rolling/expanding train/validation/OOS isolation), `StrategyResearchEngine` (grid/random search, `run_monte_carlo`), and `UnifiedResearchWorkflow` (`QualificationPolicy`, auditable `PromotionRecord`, `active_config_unchanged=True`).

---

## 8. Installation & Claude Integration Instructions
1. **Runtime (Windows PowerShell, Python 3.11+)**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -e .
   # Optional MCP server extra:
   pip install -e ".[mcp]"
   .\.venv\Scripts\python.exe scripts/setup_trademind.py
   ```
2. **Claude.ai Skill ZIP**: Upload `dist/trademind-ai-skill-0.1.0.zip` in **Customize -> Skills -> Upload skill**.
3. **Claude Code**: `.\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope project`.
4. **Tool Server**: `.\.venv\Scripts\python.exe -m trademind.mcp.server`.

---

## 9. Configuration, Troubleshooting & Known Limitations
- **Configuration**: Copy `.env.example` to `.env`; keep `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`.
- **Troubleshooting**: See [USER_GUIDE.md](USER_GUIDE.md) and [RECOVERY_AND_BACKUPS.md](RECOVERY_AND_BACKUPS.md).
- **Known Limitations**:
  - Live Claude.ai UI upload and live provider/sandbox E2E tests (`TRADEMIND_RUN_LIVE_TESTS=1`) were not executed in this offline environment.
  - OHLCV-based liquidity/sweep/order-block detection and backtest spread/slippage are model estimates, not live order-book depth.
  - `sr_reaction` and `liquidity_sweep_reversal` in `regime_intelligence.py` safely return `NO_TRADE` due to attribute-name mismatch against `LiquiditySRReport` (tracked in Phase 20.1/20.6).

---

## 10. Version Information
- **Package**: `trademind-ai`
- **Version**: `0.1.0`
- **License**: MIT
