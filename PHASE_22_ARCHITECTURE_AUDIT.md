# TradeMind AI — Phase 22 Architecture Audit & Standalone Roadmap

**Audit Scope**: Read-only repository, packaging, screenshot-workflow, and standalone-feasibility audit after Phase 21.  
**Constraints Observed**: Zero source-code modifications, zero strategy/threshold changes, zero Skill ZIP changes, no MCP or cloud infrastructure added.

---

## 1. Current Repository Architecture

TradeMind AI uses a three-layer architecture under `src/trademind/`, paired with root Skill instructions and packaging scripts:

1. **Layer 1 — Knowledge Skill (`SKILL.md`, `knowledge/`, `rules/`)**
   - [SKILL.md](file:///c:/Users/shahe/OneDrive/Desktop/Trade%20Mind%20Ai/SKILL.md): Agent entry point, progressive-disclosure routing, safety defaults (`paper`, `live_trading_enabled = false`), and tool/CLI instructions.
   - `knowledge/`: 25 numbered Markdown modules (`01`–`25`) plus `knowledge/README.md`.
   - `rules/`: `analysis_rules.md`, `signal_generation_rules.md`, `risk_management_rules.md`, and `README.md`.

2. **Layer 2 — Python Intelligence Engine (`src/trademind/intelligence/` + `src/trademind/core/`)**
   - **Core (`core/`)**: `config.py` (`pydantic-settings`), `models.py` (`OHLCVBar`, `AssetClass`, `Timeframe`, `MarketRegime`), `persistence.py` (atomic JSON + SHA-256 backups), `resilience.py`, `runtime.py`, `security.py`, `exceptions.py`.
   - **Indicators (`intelligence/indicators/`)**: `engine.py`, `momentum.py` (RSI, MACD, Stochastic), `moving_averages.py` (SMA, EMA), `trend_volatility.py` (ADX, ATR, Bollinger Bands).
   - **Market Structure & Price Action (`intelligence/analysis/`)**: `engine.py`, `market_structure.py` (swings, HH/HL/LH/LL, BOS/CHoCH), `liquidity_sr.py` (equal highs/lows, sweeps, S/R), `price_action.py`, `advanced_price_action.py` (candlestick patterns, FVG, displacement), `multi_timeframe.py`, `smc.py`, `volume_orderflow.py`, `schemas.py`.
   - **Market Data (`intelligence/market_data/`)**: `markets.py` (`MARKET_PROFILES`), `normalizer.py`, `resolver.py`, `symbols.py`, `capabilities.py`, `fallback.py`, `registry.py`, and HTTP adapters (`binance.py`, `coingecko.py`, `finnhub.py`, `fmp.py`, `alphavantage.py`).
   - **News & Calendar (`intelligence/news/`, `intelligence/calendar/`)**: `providers.py`, `fred.py`, `processor.py`, `analyzer.py`, `store.py`.
   - **Strategy & Signals (`intelligence/strategy/`, `intelligence/signals/`)**: `catalog.py`, `pipeline.py`, `selector.py`, `regime_intelligence.py`, `generator.py`, `risk.py`, `unified_signal.py`, `conversational_analysis.py`, `conversational_signals.py`, `skill_interface.py`, `skill_router.py`.

3. **Layer 3 — Execution, Backtesting, Monitoring & MCP (`src/trademind/execution/`, `src/trademind/mcp/`)**
   - **Execution (`execution/`)**: `paper/engine.py`, `approval.py`, `conversational_approval.py`, `proposal_presenter.py`, `gate.py`, `reliability.py`, `sandbox.py`, `live/executor.py`, and broker adapters (`alpaca.py`, `binance_testnet.py`, `ccxt_adapter.py`).
   - **Backtesting (`execution/backtest/`)**: `historical.py` (CSV loader, causal backtester), `engine.py`, `simulation.py`, `metrics.py`, `analytics.py`, `walk_forward.py`, `research.py`, `unified_research.py`.
   - **Tracking & Monitoring (`execution/tracking/`, `execution/monitoring/`)**: `tracker.py`, `analytics.py`, `monitor.py`, `runner.py`, `scheduler.py`.
   - **CLI & MCP**: `cli.py` (`doctor`, `paper`, `performance`, `news`, `monitor-start/stop/status`, `report`, `analyze`, `skill`) and `mcp/` (`interface.py` with 28 exposed tools, `server.py`, `tools.py`).
   - **Test Suite**: 220 tests (`209` unit + `11` integration) covering deterministic logic, mocked providers/sandboxes, MCP runtime, and packaging.

---

## 2. Existing Screenshot-Analysis Workflow

Screenshot-based chart analysis currently works in Claude Web without MCP or local Python because Claude combines multimodal vision with Layer 1 Markdown instructions (`SKILL.md`, `knowledge/05`–`10`, `14`–`18`, and `rules/`):

| Stage | Current Mechanism | Visual vs. Calculated |
| :--- | :--- | :--- |
| **Chart, Symbol & Timeframe Identification** | Claude reads ticker, exchange, and timeframe labels from the chart header and asks for clarification if cropped/ambiguous (`SKILL.md` step 3). | **Visual** |
| **Candlestick & Price-Action Interpretation** | Claude applies `knowledge/05_candlestick_analysis.md`, `06_price_action.md`, and `09_smart_money_concepts.md` to visually read wicks, bodies, engulfing/pin bars, and swings. | **Visual** |
| **Support & Resistance / Liquidity** | Claude inspects visible swing highs/lows, equal highs/lows, and consolidation zones (`knowledge/08`, `09`). | **Visual** |
| **Market Structure** | Claude visually traces HH/HL/LH/LL, BOS, and CHoCH and checks `rules/analysis_rules.md` (top-down context). | **Visual** |
| **Visible Indicators** | Claude reads plotted overlays/oscillators (e.g., EMAs, RSI, MACD, volume bars) from the screenshot if shown. | **Visual (estimated)** |
| **BUY / SELL / NO_TRADE Decision** | Claude applies `rules/signal_generation_rules.md` (`LONG`/`SHORT`/`NO_TRADE`, min R:R `1.5`, honest confidence, Tier-1 blackout reminder). | **Qualitative synthesis** |
| **Entry, Stop-Loss, Targets & R:R** | Claude estimates price levels from the chart Y-axis and computes R:R arithmetically (`rules/risk_management_rules.md` 1% cap). | **Visual levels + arithmetic** |

### Identified Weaknesses (Preserving Screenshot Capability)
1. **Imprecise Price Extraction**: Y-axis pixel reading introduces rounding/estimation error compared to exact OHLCV floats.
2. **Missing Hidden/Unplotted Indicators**: If RSI, ATR, or ADX are not plotted on the screenshot, Claude cannot compute them mathematically from pixels.
3. **No Exact Closed-Bar Verification**: Unclosed current candles in screenshots can look confirmed unless the user states bar close status.
4. **No Deterministic Strategy Scoring**: Rules are applied qualitatively rather than executed through `indicators/` + `strategy/` Python code.
5. **Skill Instruction Gap**: `SKILL.md` currently assumes either pure Layer 1 reasoning or Layer 2 CLI/MCP; it does not yet distinguish **Screenshot Mode (Mode A)**, **Quantitative CSV/JSON Mode (Mode B)**, and **Combined Mode (Mode C)**.

---

## 3. Reusable Python Modules

AST inspection of `src/trademind/` shows that the quantitative core has **no external HTTP or MCP imports**, and its mathematical logic is deterministic:

| Module Group | Direct Third-Party Imports | Transitive Blockers for Standalone Execution | Reuse Strategy |
| :--- | :--- | :--- | :--- |
| `intelligence/indicators/` (`engine.py`, `momentum.py`, `moving_averages.py`, `trend_volatility.py`) | `trademind` only | Imports `OHLCVBar` (`pydantic`) from `core/models.py` | Reuse math verbatim; replace/shim `OHLCVBar` with `@dataclass` |
| `intelligence/analysis/` (`engine.py`, `market_structure.py`, `liquidity_sr.py`, `price_action.py`, `advanced_price_action.py`, `multi_timeframe.py`, `smc.py`, `volume_orderflow.py`) | `trademind` only | Imports `pydantic` models (`core/models.py`, `analysis/schemas.py`) | Reuse algorithms verbatim with stdlib `@dataclass` models |
| `intelligence/strategy/` (`catalog.py`, `pipeline.py`, `selector.py`, `regime_intelligence.py`) | `trademind` only | Imports `pydantic` schemas (`strategy/schemas.py`, `core/models.py`) | Reuse strategy conditions & scoring logic with stdlib models |
| `intelligence/signals/` (`generator.py`, `risk.py`) | `trademind` only | Imports `pydantic` schemas (`signals/schemas.py`) and `core/exceptions.py` | Reuse R:R, stop/target, and 1% risk-sizing formulas |
| `intelligence/market_data/` (`normalizer.py`, `markets.py`, `resolver.py`, `symbols.py`) | `trademind` only | Imports `pydantic` (`BaseModel`) | Reuse gap/duplicate checks, session rules, and symbol maps |
| `execution/backtest/historical.py` (CSV parsing & timestamp normalization) | `trademind`, `pydantic` | Imports `core/persistence.py`, `simulation.py`, `markets.py` | Extract CSV/JSON OHLCV parser (`csv`, `json`, `datetime`) |
| `knowledge/loader.py` | `os`, `trademind` | Path discovery only | Not needed in container (`SKILL.md` reads `.md` directly) |

---

## 4. Standalone Execution Limitations

1. **No Outbound Internet in Claude Code Execution**: Anthropic's Skill code-execution container has **no outbound network access by default**. Modules importing `httpx` or `urllib` (`binance.py`, `coingecko.py`, `finnhub.py`, `fmp.py`, `alphavantage.py`, `news/`, `calendar/`, `brokers/`) cannot fetch live data inside Claude Web.
2. **No `pip install` in Container**: Only pre-installed container packages are available. `pydantic_settings` (`core/config.py`), `mcp` (`mcp/`), `ccxt` (`ccxt_adapter.py`), and `httpx` cannot be assumed installed. Even `pydantic` should not be assumed required for a portable standalone runner—Python **standard library only** (`csv`, `json`, `math`, `statistics`, `dataclasses`, `datetime`, `argparse`) guarantees portability across Python 3.11+ containers.
3. **Ephemeral Container Filesystem**: `core/persistence.py`, `paper/engine.py`, `tracking/tracker.py`, `approval.py`, and `monitoring/` expect persistent local `data/` storage, which does not persist across separate Claude Web conversations unless exported/re-uploaded by the user.
4. **No Live/Sandbox Broker Execution**: `execution/brokers/*` and `execution/gate.py` cannot connect to Alpaca, Binance Testnet, or CCXT inside Claude Web's isolated container.

---

## 5. Multi-Market Requirements

Derived from `MARKET_PROFILES` (`src/trademind/intelligence/market_data/markets.py`), `FeeSchedule` (`src/trademind/execution/backtest/simulation.py`), and `RiskManagementEngine` (`src/trademind/intelligence/signals/risk.py`):

| Requirement | Cryptocurrency | Forex | Stocks / Equities | Indices | Commodities |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **OHLCV Format** | `timestamp,open,high,low,close,volume` (base/quote volume) | `timestamp,open,high,low,close[,volume]` (tick volume optional/unreliable) | `timestamp,open,high,low,close,volume` (split/dividend-adjusted) | `timestamp,open,high,low,close[,volume]` (cash series often `volume=0`) | `timestamp,open,high,low,close,volume` (spot vs contract series) |
| **Trading Sessions** | 24/7 continuous (`crypto_24_7`) | Sun 22:00 UTC – Fri 22:00 UTC (Sydney/Tokyo/London/NY) | Exchange hours (e.g., NYSE/NASDAQ 14:30–21:00 UTC) | Underlying cash index exchange hours | ~23h/5d futures/spot with daily maintenance break |
| **Price Precision** | Pair-dependent (2 decimals BTC/USDT to 6–8 decimals altcoins) | 4–5 decimals (EURUSD) or 2–3 decimals (JPY pairs) | Typically 2 decimals (USD equities; sub-penny <\$1) | 2 decimals (points) | 2–4 decimals (contract/unit dependent) |
| **Contract / Instrument Specs** | Fractional base units (`min_qty`, `step_size`), spot or perp | Standard/mini/micro lots (100k / 10k / 1k units), pip value | Whole or fractional shares; ETF proxies for indices | Cash index non-tradable directly; requires ETF (`SPY`/`QQQ`) or futures multiplier | Futures contract multiplier, expiry & rollover basis risk |
| **Position Sizing** | `risk_amount / abs(entry - stop)` in base units, fee-adjusted (`2/5 bps` default) | Lot sizing via pip value & quote-to-account conversion; spread-aware | Share count `risk_amount / abs(entry - stop)` + commission (`\$1` min est.) | Proxy/CFD/futures contract sizing using point value | Contract/unit sizing with multiplier & margin disclosure |
| **Supported Timeframes** | `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`, `1w` | `1h`, `4h`, `1d`, `1w` | `1h`, `4h`, `1d`, `1w` | `1h`, `4h`, `1d`, `1w` | `1d`, `1w` (intraday if user supplies futures CSV) |
| **Missing Candle Handling** | Unexpected gaps flag data quality warning; CoinGecko `volume=0` disables volume confirmation | Weekend gaps (Fri 22:00–Sun 22:00 UTC) expected; tick volume flagged unreliable | Overnight, weekend, and holiday gaps expected; filter unclosed bars | Weekend/holiday gaps expected; volume reliability `False` for cash indices | Daily maintenance & weekend gaps expected; rollover gaps flagged |

---

## 6. Current Skill Packaging Structure

Inspected [scripts/install_skill.py](file:///c:/Users/shahe/OneDrive/Desktop/Trade%20Mind%20Ai/scripts/install_skill.py) and `dist/trademind-ai-skill.zip`:

- **Included Files (38 files, 80,851 bytes)**:
  - `trademind-ai/SKILL.md`
  - `trademind-ai/knowledge/` (26 `.md` files)
  - `trademind-ai/rules/` (4 `.md` files)
  - `trademind-ai/references/` (7 `.md` files mapped from `docs/`)
- **Executable Python Scripts**: **0** currently included (`SKILL_ITEMS = ("SKILL.md", "knowledge", "rules")`).
- **Directory Handling**: `package_skill_zip()` recursively walks `SKILL_ITEMS` directories and copies `PORTABLE_EXTRA_FILES` into `trademind-ai/<dst_rel>`. Adding a `scripts/` directory (or selective script entries) is supported by the existing packager with minimal change, provided `validate_skill_package()` allows `.py` under `trademind-ai/scripts/`.
- **Execution Instructions**: `SKILL.md` currently documents Layer 2 CLI/MCP commands (`python -m trademind ...`) and does not yet instruct Claude to execute a bundled standalone script (`python scripts/...`) on uploaded CSV/JSON files.
- **Secret Exclusion**: `_is_excluded_name()` excludes `.env`, `.env.*` (including `.env.example`), `__pycache__`, `.venv`, `.git`, caches, `.pyc`/`.pyd`/`.pyo`, and `scripts/secret_scan.py` verifies `0` findings on the ZIP. These protections remain effective and must also cover any newly bundled `scripts/` files (excluding `__pycache__`).

---

## 7. Recommended Future Architecture

Preserve Layer 1 (`SKILL.md`, `knowledge/`, `rules/`), Layer 2 (`src/trademind/intelligence/`), and Layer 3 (`src/trademind/execution/`) intact, and introduce a **zero-dependency standalone engine** inside `trademind-ai/scripts/` supporting three unified reporting modes:

- **MODE A — Screenshot-Based Chart Analysis (Preserved)**
  - **Input**: User-uploaded chart screenshot(s) (PNG/JPG/WebP).
  - **Pipeline**: Claude vision + `knowledge/05`–`10` + `rules/` → qualitative structure, S/R, visible indicator reading, arithmetic R:R, and `LONG`/`SHORT`/`NO_TRADE` report.
  - **Data Source Tag**: `chart_screenshot (visual_interpretation)` with explicit precision/indicator limitations.
- **MODE B — Quantitative CSV/JSON Analysis (New Standalone Engine)**
  - **Input**: User-uploaded OHLCV CSV or JSON file (plus optional account size, risk %, asset class, timeframe).
  - **Pipeline**: Claude executes bundled stdlib-only `scripts/standalone_engine.py` → OHLCV schema validation & market-profile gap checks → exact indicators (EMA, SMA, RSI, MACD, ATR, ADX, BB) → market structure & S/R → strategy evaluation & confluence → risk/position sizing → structured JSON → Claude renders unified TradeMind report.
  - **Data Source Tag**: `uploaded_ohlcv_dataset (deterministic_calculation)` with dataset coverage, bar count, and any missing-candle/volume caveats.
- **MODE C — Combined Screenshot + Quantitative Analysis**
  - **Input**: Both chart screenshot(s) and OHLCV CSV/JSON file.
  - **Pipeline**: Run Mode B deterministic calculation on the dataset + Mode A visual inspection of plotted annotations/context → cross-check visual levels against calculated swing/S/R/indicator values → flag any discrepancy (e.g., stale CSV vs newer screenshot) → produce unified report clearly attributing **calculated facts** vs **visual observations**.

All three modes emit a consistent report schema: **Metadata & Data Source Attribution**, **Market Context & Regime**, **Technical & Structure Evidence**, **Decision (`LONG` / `SHORT` / `NO_TRADE`)**, **Trade Parameters (Entry, SL, TP1/TP2/TP3, R:R, Position Size)**, **Invalidation**, and **Explicit Limitations**.

---

## 8. Detailed Phases 23–28 Roadmap

### Phase 23 — Standalone Data Ingestion & Validation Core (Stdlib Only)
- **Objectives**: Build stdlib-only OHLCV CSV/JSON loader, timestamp/timezone normalizer, market-profile validator, and parity tests against `historical.py` / `normalizer.py`.
- **Reuse**: Logic from `execution/backtest/historical.py`, `intelligence/market_data/normalizer.py`, `markets.py`.
- **New Files**: `scripts/standalone/` (or single-file `scripts/standalone_engine.py` data module) + `tests/unit/test_standalone_data_phase23.py`.
- **Modified Files**: None in `src/trademind/`.
- **Dependencies**: Python 3.11+ stdlib (`csv`, `json`, `datetime`, `dataclasses`, `math`).
- **Tests**: Unit tests for CSV/JSON dialects, ISO/epoch timestamps, unsorted/duplicate/incomplete bars, market-specific weekend/holiday gap rules across all 5 asset classes.
- **Deliverables**: Validated stdlib OHLCV dataset parser & coverage report.
- **Completion Criteria**: 100% pass on unit tests, `ruff`, `mypy`, zero third-party imports.
- **Risks/Limitations**: CSV headers vary across TradingView/Binance/brokers; requires flexible column-alias mapping.

### Phase 24 — Standalone Indicators, Structure & Strategy Parity
- **Objectives**: Port deterministic indicator math, swing/S/R structure detection, regime classification, and strategy evaluation rules into the stdlib standalone engine with numerical parity checks against `src/trademind/intelligence/`.
- **Reuse**: `indicators/*.py`, `analysis/market_structure.py`, `analysis/liquidity_sr.py`, `strategy/regime_intelligence.py`, `strategy/pipeline.py`.
- **New Files**: Standalone indicator/structure/strategy modules (or sections) + `tests/unit/test_standalone_strategy_parity_phase24.py`.
- **Modified Files**: None in `src/trademind/intelligence/`.
- **Dependencies**: Phase 23.
- **Tests**: Numerical parity tests comparing `src/trademind/intelligence/` outputs vs standalone stdlib outputs on identical OHLCV fixtures.
- **Deliverables**: Offline indicator + structure + strategy evaluator with verified parity.
- **Completion Criteria**: Parity tests pass within floating-point tolerance (`1e-9`) and `NO_TRADE` triggers identically on insufficient/conflicting data.
- **Risks/Limitations**: Maintaining two copies risks drift; mitigated by mandatory parity tests in CI.

### Phase 25 — Standalone Signal, Risk Sizing & JSON Report Engine
- **Objectives**: Implement deterministic `LONG` / `SHORT` / `NO_TRADE` signal generation, asset-class-aware position sizing, R:R enforcement (`>= 1.5`), and Mode B JSON output schema matching `rules/signal_generation_rules.md` and `rules/risk_management_rules.md`.
- **Reuse**: `intelligence/signals/generator.py`, `intelligence/signals/risk.py`, `execution/backtest/simulation.py`.
- **New Files**: Standalone signal/risk/CLI formatter + `tests/unit/test_standalone_signal_risk_phase25.py`.
- **Modified Files**: None in `src/trademind/`.
- **Dependencies**: Phases 23–24.
- **Tests**: Unit tests for all 5 markets (crypto units, forex lots, equity shares, index proxy warning, commodity contract warning), `NO_TRADE` on low R:R or missing inputs, and JSON schema validation.
- **Deliverables**: End-to-end runnable CLI `python scripts/standalone_analyze.py <file> ... --json`.
- **Completion Criteria**: Clean CLI execution on sample CSV/JSON with zero external dependencies.
- **Risks/Limitations**: If account equity or contract multiplier is omitted by user, position sizing must explicitly report `"unavailable_missing_inputs"` rather than guessing.

### Phase 26 — Skill Instructions & Unified Mode A / B / C Routing
- **Objectives**: Update `SKILL.md` and add a concise standalone reference guide defining Mode A (Screenshot), Mode B (Quantitative CSV/JSON), and Mode C (Combined) workflows, preserving existing screenshot behavior completely.
- **Reuse**: `SKILL.md`, `rules/*.md`, `docs/CONVERSATIONAL_SIGNALS.md`.
- **New Files**: `docs/STANDALONE_ANALYSIS_GUIDE.md` (mapped to `references/`).
- **Modified Files**: `SKILL.md`, `docs/SKILL_ARCHITECTURE_AND_INVOCATION.md`.
- **Dependencies**: Phase 25.
- **Tests**: Skill instruction validation & regression check confirming screenshot workflow remains intact.
- **Deliverables**: Updated `SKILL.md` with clear Mode A / B / C decision tree and output contract.
- **Completion Criteria**: `SKILL.md` stays concise, preserves screenshot analysis, and never instructs Claude to fabricate live data.
- **Risks/Limitations**: Overly long `SKILL.md` degrades context efficiency; keep detailed CSV schemas in `references/STANDALONE_ANALYSIS_GUIDE.md`.

### Phase 27 — Skill ZIP Packaging & Secret-Scan Integration
- **Objectives**: Bundle the standalone Python script(s) into `trademind-ai/scripts/` inside `dist/trademind-ai-skill.zip`, update `validate_skill_package()` and `scripts/secret_scan.py`, and verify zero secrets/caches are packaged.
- **Reuse**: `scripts/install_skill.py`, `scripts/secret_scan.py`.
- **New Files**: `tests/unit/test_standalone_packaging_phase27.py`.
- **Modified Files**: `scripts/install_skill.py`, `tests/unit/test_claude_packaging_phase15_2.py`, `tests/integration/test_phase15_6_e2e_and_packaging.py`.
- **Dependencies**: Phases 25–26.
- **Tests**: Packaging tests extracting the ZIP into an isolated temp directory (without `src/` on `PYTHONPATH`) and executing the bundled script on sample CSV/JSON data.
- **Deliverables**: Updated `dist/trademind-ai-skill.zip` and `dist/trademind-ai-skill-0.1.0.zip`.
- **Completion Criteria**: Isolated ZIP extraction + script execution succeeds with stdlib only; `secret_scan.py` returns `0` findings.
- **Risks/Limitations**: Must ensure `__pycache__` generated during tests is never swept into the ZIP.

### Phase 28 — End-to-End Verification & Claude Host Validation
- **Objectives**: Run full regression suite (`ruff`, `mypy`, `pytest`, `secret_scan.py`), verify Mode A / B / C test scenarios in an isolated stdlib-only environment, and prepare a Claude Web manual acceptance checklist (Screenshot, CSV/JSON, Combined).
- **Reuse**: Existing test harness and `tests/integration/test_phase21_4_claude_e2e.py`.
- **New Files**: `tests/integration/test_standalone_e2e_phase28.py`.
- **Modified Files**: Documentation updates if needed (`docs/INSTALLATION.md`, `README.md`).
- **Dependencies**: Phases 23–27.
- **Tests**: Isolated subprocess test (`python -I` / empty `PYTHONPATH`) running the extracted ZIP script end-to-end for crypto, forex, equity, index, and commodity CSVs.
- **Deliverables**: Final Phase 28 verification report and release ZIPs ready for Claude Web upload testing.
- **Completion Criteria**: All automated tests pass; manual Claude Web upload test checklist verified.
- **Risks/Limitations**: Actual Claude Web container behavior (file upload paths, timeout limits) must be confirmed in a real Claude Web session.

---

## 9. Risk Assessment

| Risk | Severity | Mitigation |
| :--- | :--- | :--- |
| **Breaking existing screenshot analysis** | High | Keep Mode A rules untouched in `SKILL.md` and `rules/`; add Mode B/C as additive paths. |
| **Algorithmic drift between `src/trademind/` and standalone script** | Medium | Enforce numerical parity unit tests in Phase 24 comparing both engines on identical fixtures. |
| **Hidden third-party import in standalone script** | High | Test extracted ZIP script with `python -I` / isolated venv containing **no** third-party packages. |
| **User uploads incomplete/malformed CSV or non-standard columns** | Medium | Support common OHLCV aliases (`time`/`date`/`timestamp`, `vol`/`volume`) and fail closed with `NO_TRADE` + clear error message. |
| **Misleading confidence or missing macro context in offline mode** | Medium | Require every Mode B/C report to disclose `"news_and_calendar_not_checked_offline"` when offline. |

---

## 10. Final Acceptance Criteria (Before Considering Phases 23–28 Complete)

1. **Screenshot Preservation**: Mode A chart screenshot analysis still works identically without requiring CSV uploads.
2. **Stdlib Isolation**: The script bundled in `trademind-ai/scripts/` runs inside an isolated Python 3.11+ environment with **zero** third-party packages (`pip list` empty) and **no** `src/` directory.
3. **Quantitative Accuracy**: Mode B CSV/JSON analysis achieves numerical parity with `src/trademind/intelligence/` indicators and `NO_TRADE` safety gates.
4. **Security & Safety**: `scripts/secret_scan.py` reports `0` findings on repo and ZIP; `.env` / `.env.*` remain excluded from the ZIP; `TRADEMIND_EXECUTION__MODE=paper` and `live_trading_enabled=false` remain unchanged.
5. **All Checks Passing**: `ruff format --check`, `ruff check .`, `mypy src`, and `pytest` pass with 0 failures after Phase 28.
