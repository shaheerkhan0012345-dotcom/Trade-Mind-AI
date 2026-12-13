# TradeMind AI — Architecture & Module Responsibilities

TradeMind AI is structured into three strictly decoupled layers connected by
typed Pydantic data models and Python `Protocol` interfaces in
`src/trademind/core/`.

```text
+-------------------------------------------------------------------+
| Layer 1: Knowledge Skill (SKILL.md, knowledge/, rules/)           |
| - Agent discovery & progressive disclosure                        |
| - 25 domain knowledge modules                                     |
| - Analysis, signal-generation, and risk-management rules          |
+---------------------------------+---------------------------------+
                                  | Reads & applies rules
                                  v
+-------------------------------------------------------------------+
| Layer 2: Intelligence Engine (src/trademind/intelligence/)        |
| - MarketDataProvider -> OHLCV / Quotes                            |
| - NewsProvider       -> Financial News                            |
| - CalendarProvider   -> Economic Events                           |
| - IndicatorEngine    -> Technical Indicators                      |
| - MarketAnalyzer     -> Regime & Structure Analysis               |
| - StrategySelector   -> Candidate Strategy Selection              |
| - SignalGenerator    -> Risk-Validated TradeSignal                |
+---------------------------------+---------------------------------+
                                  | Emits validated TradeSignal
                                  v
+-------------------------------------------------------------------+
| Layer 3: Execution Layer (src/trademind/execution/)               |
| - Pre-trade Risk Gate (enforces RiskSettings)                     |
| - PaperTradingEngine (default)                                    |
| - TradeMonitor (open positions, PnL, stop/target tracking)        |
| - BrokerAdapter / Authorized LiveExecutor (explicit opt-in only)  |
+-------------------------------------------------------------------+
```

---

## Layer 1: Knowledge Skill

- **`SKILL.md`**: Entry point following the [Agent Skills](https://agentskills.io)
  specification. Provides YAML frontmatter (`name`, `description`, `license`,
  `compatibility`, `metadata`) and core agent operating instructions.
- **`knowledge/`**: 25 focused Markdown modules grouped into 5 domains:
  1. Market Structure (`01_market_structure/`)
  2. Price Action (`02_price_action/`)
  3. Technical Indicators (`03_technical_indicators/`)
  4. Risk & Execution (`04_risk_and_execution/`)
  5. Macro & Sentiment (`05_macro_and_sentiment/`)
- **`rules/`**: Deterministic rulebooks for market analysis, signal
  qualification, and risk governance.
- **`src/trademind/knowledge/`**: Python loader/registry for programmatic
  discovery and validation of Layer 1 knowledge modules and rules.

---

## Layer 2: Intelligence Engine (`src/trademind/intelligence/`)

| Package | Responsibility | Core Interface (`core/interfaces.py`) |
| :--- | :--- | :--- |
| `market_data/` | Fetch historical OHLCV bars and live quotes from market APIs | `MarketDataProvider` |
| `news/` | Fetch and normalize financial news and sentiment metadata | `NewsProvider` |
| `calendar/` | Fetch scheduled macroeconomic releases and event impact levels | `CalendarProvider` |
| `indicators/` | Pure, deterministic technical indicator calculations | `IndicatorCalculator` |
| `analysis/` | Synthesize market regime, trend, volatility, and key levels | `MarketAnalyzer` |
| `strategy/` | Select and parameterize strategies suited to the current regime | `StrategySelector` |
| `signals/` | Produce structured, risk-checked `TradeSignal` objects | `SignalGenerator` |

---

## Layer 3: Execution Layer (`src/trademind/execution/`)

| Package | Responsibility | Core Interface (`core/interfaces.py`) |
| :--- | :--- | :--- |
| `paper/` | Simulated order matching, virtual portfolio, and fill tracking | `ExecutionEngine` |
| `monitoring/` | Track active orders, open positions, unrealized PnL, and alerts | `TradeMonitor` |
| `brokers/` | Standardized adapter contract for external brokers/exchanges | `BrokerAdapter` |
| `live/` | Authorization-gated live execution wrapper with hard safety checks | `ExecutionEngine` |

---

## Core Foundation (`src/trademind/core/`)

- **`config.py`**: `pydantic-settings` configuration hierarchy (`Settings`)
  loading from environment variables, `.env`, and `pyproject.toml`. Secrets use
  `SecretStr`.
- **`models.py`**: Immutable/validated Pydantic v2 domain models (`OHLCVBar`,
  `NewsItem`, `EconomicEvent`, `IndicatorResult`, `MarketAnalysis`,
  `TradeSignal`, `OrderRequest`, `OrderResult`, `Position`).
- **`interfaces.py`**: `typing.Protocol` definitions for every boundary between
  Layer 1, Layer 2, and Layer 3.
- **`exceptions.py`**: Structured exception hierarchy rooted at `TradeMindError`.
- **`logging.py`**: Standardized logging setup with text/JSON formatting and
  automatic secret redaction.
