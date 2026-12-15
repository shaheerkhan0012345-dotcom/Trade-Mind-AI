---
name: trademind-ai
description: >-
  Universal AI trading intelligence skill for market analysis, technical and
  macro evaluation, risk-governed signal generation, and paper or authorized
  live execution. Use when analyzing financial markets (equities, crypto, FX,
  commodities), evaluating trading setups, calculating risk parameters, or
  running TradeMind AI intelligence and execution workflows.
license: MIT
compatibility: >-
  Requires Python 3.11+ for the Intelligence Engine and Execution Layer.
  Knowledge modules and rules are plain Markdown and work across any Agent
  Skills-compatible AI assistant without runtime dependencies.
metadata:
  author: TradeMind AI Contributors
  version: "0.1.0"
  architecture: three-layer
  spec: https://agentskills.io
---

# TradeMind AI — Universal Trading Intelligence Skill

TradeMind AI is an open-source, three-layer trading intelligence system designed
to give AI agents disciplined market analysis, structured signal generation,
and risk-first execution workflows.

> [!IMPORTANT]
> **Safety & Authorization Default**: TradeMind AI defaults to `paper` execution
> mode with `live_trading_enabled = false`. Never attempt live order execution
> unless explicitly authorized by the user and configured in the execution
> environment.

---

## Three-Layer Architecture

1. **Layer 1 — Knowledge Skill (`SKILL.md`, `knowledge/`, `rules/`)**
   - Universal trading instructions, 25 modular knowledge references, and
     deterministic analysis, signal-generation, and risk-management rules.
   - Uses progressive disclosure: load only the specific knowledge module or
     rule file relevant to the current market question or setup.
2. **Layer 2 — Intelligence Engine (`src/trademind/intelligence/`)**
   - Python modules for market data ingestion, financial news, economic
     calendar events, technical indicator computation, market regime analysis,
     strategy selection, and validated signal generation.
3. **Layer 3 — Execution Layer (`src/trademind/execution/`)**
   - Paper trading simulator, trade/position monitoring, broker/exchange
     adapters, and optional explicitly authorized live execution with hard
     pre-trade risk checks.

---

## Agent Operating Workflow

When a user asks for market analysis, a trade setup, or execution support:

1. **Clarify Scope & Asset Context**
   - Identify the asset/symbol, timeframe, trading style (intraday, swing,
     position), and whether the user wants analysis only, a paper trade, or
     backtest/simulation.
2. **Consult Layer 1 Knowledge & Rules (Progressive Disclosure)**
   - Use `knowledge/README.md` to locate and read only the relevant modules
     for the task:
     - **Asset & Market Context**: `01` (Fundamentals), `02` (Crypto), `03` (FX), `04` (Stocks/Indices/Commodities).
     - **Technical & Order Flow**: `05` (Candlesticks), `06` (Price Action), `07` (Indicators), `08` (Chart Analysis), `09` (SMC), `10` (Volume & Order Flow).
     - **Macro, News & Setups**: `11`–`13` (News & Calendar), `14`–`16` (Strategies, Models, Setup Recognition).
     - **Risk, Execution, Quant & Compliance**: `17`–`19` (Risk, Money Management, Execution), `20`–`22` (Quant, Backtesting, Evaluation), `23`–`25` (Psychology, Portfolio Monitoring, Regulations).
   - Apply the rules in `rules/` for analysis structure, signal qualification,
     and risk sizing before proposing any trade idea.
3. **Select Analysis Mode Automatically (Preserving Screenshot & Standalone Modes)**
   - **Screenshot only** → **Visual Analysis Mode**: Inspect uploaded chart screenshot using `knowledge/README.md` (modules `05`–`10`) and `rules/README.md`. Identify visible structure, S/R, plotted indicators, entry/SL/targets, and uncertainty. Never present visual estimates as exact quantitative calculations; disclose unreadable price labels or missing indicators.
   - **OHLCV CSV or JSON only** → **Quantitative Analysis Mode**: When Claude's code-execution tool is available, run `python scripts/standalone_analyze.py <uploaded_file> --symbol <SYM> --market <MARKET> --timeframe <TF>` (stdlib only, no MCP/internet/API keys/user Python install required; see `references/DUAL_MODE_ANALYSIS.md`). If code execution is unavailable or fails, explain the limitation in plain language and never fabricate indicators or signals.
   - **Screenshot + OHLCV CSV/JSON** → **Combined Analysis Mode**: Perform Visual Analysis and Quantitative Analysis independently, then compare trend, structure, momentum, S/R, indicators, strategy direction, entry, SL, and R:R. Never force agreement; if they conflict, explain why and emit `NO_TRADE`.
   - **Error Handling**: If an uploaded file has an unsupported format, missing OHLCV columns, invalid candles, insufficient history (`< 30` bars), or missing market metadata (e.g., Forex pip value or Index/Commodity contract multiplier), explain the issue clearly in plain language and return `NO_TRADE` or omit unverified sizing rather than guessing.
   - **Unified Report Format**: Present all 15 sections (`Market and timeframe`, `Analysis mode`, `Data quality`, `Market direction`, `Market structure`, `Indicator analysis`, `Strategy evaluation`, `Entry`, `Stop loss`, `Targets`, `Risk/reward`, `Confidence and uncertainty`, `Reasons supporting the decision`, `Reasons against the decision`, `Final result`) and tag values as `[visually_estimated]`, `[quantitatively_calculated]`, or `[user_provided]`.
4. **Invoke Layer 2 Intelligence (When Local Runtime/MCP Is Connected)**
   - Never pretend Python or live market data is available if no CLI or MCP
     server is connected. When connected, route requests through:
     - CLI: `python -m trademind skill --query "<user request>"` (or `analyze`,
       `doctor`, `news`, `paper`, `performance`).
     - `SkillEngineInterface` (`run_unified_analysis`, `compare_instruments`,
       `run_strategy_research`, `compare_backtest_strategies`, `get_market_data`,
       `generate_signal`, `explain_signal`, `get_paper_account`, `get_positions`,
       `get_performance_report`) and `TradeMindMCPTools` (`get_market_price`,
       `get_historical_candles`, `get_market_overview`, `search_financial_news`,
       `get_economic_calendar`, `get_asset_information`, `calculate_indicators`,
       `analyze_market`, `evaluate_strategies_and_signal`,
       `get_paper_portfolio`, `get_performance_summary`).
   - Verified market & timeframe coverage: `crypto` (`1m`–`1w`), `forex` (`1h`,
     `4h`, `1d`, `1w`; tick volume unreliable), `equity` (`1h`, `4h`, `1d`,
     `1w`), `index` (`1h`, `4h`, `1d`, `1w`; cash index non-tradable reference),
     `commodity` (`1d`, `1w`).
   - If the instrument or timeframe is ambiguous, ask a concise clarification
     question—never guess an instrument or fabricate prices, indicators, or news.
   - `NO_TRADE` is a valid first-class outcome whenever data is stale,
     conflicts exist, or R:R/risk rules fail; never invent entry/stop/target
     levels for `NO_TRADE`.
4. **Enforce Risk Governance & Manual Approval Before Layer 3 Execution**
   - Every proposed signal must include entry, stop-loss, take-profit/targets,
     risk-reward ratio, position size, and invalidation criteria.
   - Present a `PENDING_REVIEW` proposal and wait for explicit user approval
     referencing the exact signal ID before `ExecutionGate` routes to paper or
     configured sandbox adapters (`TRADEMIND_EXECUTION__MODE=paper`,
     `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`).
5. **Conversational Examples & Troubleshooting**
   - Examples: `"Analyze BTCUSDT on 1h"`, `"Analyze EURUSD on 4h"`, `"Analyze AAPL on 1d"`,
     `"Compare BTCUSDT and ETHUSDT"`, `"Explain why the latest signal is NO_TRADE"`,
     `"Review/Approve/Reject SIG-123"`, `"Backtest trend_following on BTCUSDT 1h"`.
   - Troubleshooting: run `python -m trademind doctor` to inspect provider
     credentials/connectivity and `references/RECOVERY_AND_BACKUPS.md` for state recovery.

---

## Package & Reference Navigation

| Path | Purpose |
| :--- | :--- |
| `knowledge/README.md` | Index of the 25 trading knowledge modules |
| `rules/README.md` | Analysis, signal-generation, and risk-management rules |
| `references/INSTALLATION.md` | Platform-specific setup for Claude, Codex, Antigravity, Gemini CLI |
| `references/CONVERSATIONAL_SIGNALS.md` | Signal generation, `NO_TRADE`, and explanation workflow |
| `references/DUAL_MODE_ANALYSIS.md` | Screenshot, Quantitative CSV/JSON, Combined mode & 15-section report |
| `references/RESEARCH_AND_BACKTESTING.md` | Backtesting, walk-forward, optimization, and metrics guide |
| `references/SANDBOX_INTEGRATION_GUIDE.md` | Sandbox broker setup and order-status verification |
| `references/RECOVERY_AND_BACKUPS.md` | Atomic persistence, SHA-256 backup, and restart recovery |
