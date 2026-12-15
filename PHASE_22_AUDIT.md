# TradeMind AI — Phase 22 Technical Audit

**Status**: Audit Only (No source code, strategies, thresholds, or Skill packages modified).

---

## 1. Existing Architecture

TradeMind AI is organized into three layers under `src/trademind/` plus root Skill packaging and documentation:

1. **Layer 1 — Knowledge & Rules (`SKILL.md`, `knowledge/`, `rules/`)**
   - `SKILL.md`: Entry point for AI assistants; defines progressive-disclosure routing, safety defaults (`TRADEMIND_EXECUTION__MODE=paper`, `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`), and CLI/MCP invocation instructions.
   - `knowledge/`: 25 numbered Markdown modules (`01`–`25`) + `knowledge/README.md`.
   - `rules/`: `analysis_rules.md`, `signal_generation_rules.md`, `risk_management_rules.md`, `README.md`.
   - **Screenshot Workflow**: Works directly in Claude Web via multimodal vision + Layer 1 Markdown rules (visual symbol/timeframe reading, candle/S&R/structure inspection, arithmetic R:R).

2. **Layer 2 — Intelligence Engine (`src/trademind/intelligence/`, `src/trademind/core/`)**
   - `core/`: `config.py`, `models.py`, `persistence.py`, `resilience.py`, `runtime.py`, `security.py`, `exceptions.py`.
   - `intelligence/indicators/`: `engine.py`, `momentum.py`, `moving_averages.py`, `trend_volatility.py`.
   - `intelligence/analysis/`: `engine.py`, `market_structure.py`, `liquidity_sr.py`, `price_action.py`, `advanced_price_action.py`, `multi_timeframe.py`, `smc.py`, `volume_orderflow.py`, `schemas.py`.
   - `intelligence/market_data/`: `markets.py`, `normalizer.py`, `resolver.py`, `symbols.py`, `capabilities.py`, `fallback.py`, `registry.py`, plus HTTP adapters (`binance.py`, `coingecko.py`, `finnhub.py`, `fmp.py`, `alphavantage.py`).
   - `intelligence/news/` & `intelligence/calendar/`: `providers.py`, `fred.py`, `processor.py`, `analyzer.py`, `store.py`.
   - `intelligence/strategy/` & `intelligence/signals/`: `catalog.py`, `pipeline.py`, `selector.py`, `regime_intelligence.py`, `generator.py`, `risk.py`, `unified_signal.py`, `conversational_analysis.py`, `conversational_signals.py`, `skill_interface.py`, `skill_router.py`.

3. **Layer 3 — Execution, Backtesting, Monitoring & MCP (`src/trademind/execution/`, `src/trademind/mcp/`)**
   - `execution/`: `paper/engine.py`, `approval.py`, `conversational_approval.py`, `proposal_presenter.py`, `gate.py`, `reliability.py`, `sandbox.py`, `live/executor.py`, and broker adapters (`alpaca.py`, `binance_testnet.py`, `ccxt_adapter.py`).
   - `execution/backtest/`: `historical.py`, `engine.py`, `simulation.py`, `metrics.py`, `analytics.py`, `walk_forward.py`, `research.py`, `unified_research.py`.
   - `execution/tracking/` & `execution/monitoring/`: `tracker.py`, `analytics.py`, `monitor.py`, `runner.py`, `scheduler.py`.
   - `cli.py` & `mcp/`: CLI entry point (`trademind`) and MCP server (`interface.py` with 28 exposed tools, `server.py`, `tools.py`).

---

## 2. Reusable Modules for Standalone Quantitative Analysis

AST import inspection confirms that the core quantitative calculation modules have **zero direct HTTP, MCP, or database imports**:

| Domain | Existing Modules | Reusable Logic |
| :--- | :--- | :--- |
| **Indicators** | `intelligence/indicators/engine.py`, `momentum.py`, `moving_averages.py`, `trend_volatility.py` | SMA, EMA, RSI, MACD, Stochastic, ADX, ATR, Bollinger Bands |
| **Market Structure** | `intelligence/analysis/engine.py`, `market_structure.py` | Swing highs/lows, HH/HL/LH/LL, BOS, CHoCH, trend classification |
| **Support/Resistance & Liquidity** | `intelligence/analysis/liquidity_sr.py` | Equal highs/lows, sweep detection, dynamic S/R zones |
| **Price Action & SMC** | `intelligence/analysis/price_action.py`, `advanced_price_action.py`, `smc.py`, `volume_orderflow.py` | Engulfing, pin bar, hammer/shooting star, FVG, displacement |
| **Strategy Evaluation** | `intelligence/strategy/catalog.py`, `pipeline.py`, `selector.py`, `regime_intelligence.py` | Regime classification, strategy eligibility, confluence scoring |
| **Signal Generation** | `intelligence/signals/generator.py` | `LONG` / `SHORT` / `NO_TRADE` gating, entry/SL/TP1–TP3, R:R >= 1.5 |
| **Risk Management** | `intelligence/signals/risk.py`, `execution/backtest/simulation.py` | 1% risk cap, fee/slippage friction, asset-class sizing |
| **Market Normalization** | `intelligence/market_data/normalizer.py`, `markets.py`, `resolver.py`, `symbols.py`, `execution/backtest/historical.py` | CSV OHLCV parsing, UTC normalization, gap/duplicate filtering, 5-market profiles |

---

## 3. Dependency Problems

1. **`pydantic` Coupling**: Every schema (`core/models.py`, `intelligence/*/schemas.py`, `markets.py`) inherits from `pydantic.BaseModel`. Even pure math modules (`indicators/*`, `analysis/*`, `strategy/*`, `signals/*`) import `OHLCVBar` or schema classes from `trademind`, creating a transitive dependency on `pydantic`.
2. **`pydantic_settings` Coupling**: `core/config.py` requires `pydantic_settings` and reads `.env`/environment variables.
3. **`httpx` Coupling**: All market-data adapters (`binance.py`, `coingecko.py`, `finnhub.py`, `fmp.py`, `alphavantage.py`), calendar/news providers (`fred.py`, `providers.py`), and broker adapters (`alpaca.py`, `binance_testnet.py`) require `httpx`.
4. **Optional Heavy Dependencies**: `mcp` (`mcp>=1.0`), `ccxt`, `pandas`, `numpy`, `fastapi`, `uvicorn` are optional extras in `pyproject.toml` and cannot be assumed present in Claude Web's container.

---

## 4. Execution Limitations in Claude's Code-Execution Environment

| Limitation | Affected Modules | Impact in Standalone Claude Web |
| :--- | :--- | :--- |
| **No outbound internet by default** | `binance.py`, `coingecko.py`, `finnhub.py`, `fmp.py`, `alphavantage.py`, `news/*`, `calendar/*`, `brokers/*` | Cannot fetch live prices, candles, news, or macro events inside Claude's container. |
| **No `pip install` at runtime** | Any module importing `httpx`, `pydantic_settings`, `mcp`, `ccxt` (and `pydantic` if absent) | Scripts must run on **Python 3.11+ standard library only** (`csv`, `json`, `math`, `statistics`, `dataclasses`, `datetime`). |
| **API keys required** | `finnhub.py`, `fmp.py`, `alphavantage.py`, `fred.py`, `alpaca.py`, `binance_testnet.py` | Forex, Stocks, Indices, Commodities, and Brokers cannot be queried without user credentials + network. |
| **Ephemeral container disk** | `core/persistence.py`, `paper/engine.py`, `tracking/tracker.py`, `approval.py`, `monitoring/*`, `cache.py` | Persistent `data/` state does not survive across separate Claude Web sessions. |
| **Pure stdlib capable** | None directly without removing `pydantic` imports, **except** `knowledge/loader.py` | Indicator/structure/strategy/signal math must be exposed via a stdlib-only runner in `scripts/`. |

---

## 5. Packaging Audit (`scripts/install_skill.py` & `dist/trademind-ai-skill.zip`)

- **Current ZIP generation**: `package_skill_zip()` bundles `SKILL_ITEMS = ("SKILL.md", "knowledge", "rules")` plus `PORTABLE_EXTRA_FILES` (`7` docs mapped to `references/`) into `trademind-ai/<path>`.
- **Current ZIP contents**: `38` Markdown files (`80,851` bytes), **0 `.py` files**.
- **Validation**: `validate_skill_package()` checks the `trademind-ai/` root wrapper, `_is_excluded()` rules (blocking `.env`, `.env.*`, `__pycache__`, `.pyc`, etc.), and `SKILL.md` YAML frontmatter (`name`, `description`, `compatibility`).
- **Adding standalone scripts**: `package_skill_zip()` and `install_skill()` can include standalone `.py` scripts cleanly via `PORTABLE_EXTRA_FILES` (e.g., mapping `("scripts/standalone_analyze.py", "scripts/standalone_analyze.py")`) without bundling `src/`, `.env*`, or `__pycache__/`.
