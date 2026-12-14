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
3. **Invoke Layer 2 Intelligence (When Available)**
   - Route conversational requests through the Python engine instead of
     duplicating calculations in prose:
     - CLI: `python -m trademind skill --query "<user request>"` (or `analyze`,
       `doctor`, `news`, `paper`, `performance`).
     - MCP (`TradeMindMCPTools`): `get_market_price`, `get_historical_candles`,
       `get_market_overview`, `search_financial_news`, `get_economic_calendar`,
       `get_asset_information`, `calculate_indicators`, `analyze_market`,
       `evaluate_strategies_and_signal`, `get_paper_portfolio`,
       `get_performance_summary`.
   - If the instrument or timeframe is ambiguous, ask a concise clarification
     question—never guess an instrument or fabricate prices, indicators, or news.
   - Structure trading-analysis responses into all 11 sections:
     (1) Market & instrument, (2) Data timestamp & freshness, (3) Market
     condition, (4) Relevant technical evidence, (5) News & event context,
     (6) Strategy evaluations, (7) Signal (`BUY`, `SELL`, or `NO_TRADE`),
     (8) Entry & invalidation, (9) Stop loss & targets, (10) Position sizing &
     risk, (11) Reasons & limitations.
4. **Enforce Risk Governance Before Layer 3 Execution**
   - Every proposed signal must include entry, stop-loss, take-profit/targets,
     risk-reward ratio, position size, and invalidation criteria.
   - Reject any setup that violates risk limits (e.g., missing stop-loss,
     excessive account risk, or conflicting high-impact macro event rules).
5. **Execute Only Within Authorized Mode**
   - Route simulated orders through the Paper Trading engine by default.
   - Live execution requires `TRADEMIND_EXECUTION__MODE=live`,
     `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=true`, and explicit user confirmation.

---

## Repository Navigation

| Path | Purpose |
| :--- | :--- |
| `knowledge/README.md` | Index of the 25 trading knowledge modules |
| `rules/README.md` | Analysis, signal-generation, and risk-management rules |
| `docs/ARCHITECTURE.md` | Three-layer architecture, module responsibilities, and data flow |
| `docs/INSTALLATION.md` | Platform-specific setup for Claude, Codex, Antigravity, Gemini CLI |
| `DEVELOPMENT_ROADMAP.md` | Phased implementation roadmap |
| `src/trademind/` | Python package for Layer 2 (Intelligence) and Layer 3 (Execution) |
| `.env.example` | Environment variable template for configuration and API keys |
