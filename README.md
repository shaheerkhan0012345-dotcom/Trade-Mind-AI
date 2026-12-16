# TradeMind AI (`v0.4.0`)

**Open-Source Conversational AI Trading Intelligence Skill & Python Quantitative Engine**

TradeMind AI is a downloadable AI trading skill backed by a Python quantitative analysis, backtesting, and paper/sandbox execution engine. It is **not** a website, dashboard, or GUI application—it works directly through Claude and other Agent Skills-compatible AI assistants, or via the optional local CLI and MCP server.

> [!WARNING]
> **Educational & Analytical Use Only**: TradeMind AI is **not** financial advice and does **not** guarantee profitable trades or predictive accuracy.  
> **Execution Safety Default**: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` are enforced by default.

---

## 1. Main Features

- **25-Module Trading Knowledge Base (`knowledge/`, `rules/`)**: Structured Markdown references covering market fundamentals, crypto, forex, equities/indices/commodities, candlestick & price-action analysis, technical indicators, market structure, macro news, strategy selection, risk management, quantitative backtesting, and regulations.
- **Screenshot Chart Analysis (Visual Mode)**: Multimodal analysis of uploaded chart screenshots using `SKILL.md`, `knowledge/`, and `rules/`—identifying visible market structure, support/resistance, plotted indicators, and arithmetic risk/reward while tagging values as `[visually_estimated]`.
- **Quantitative CSV/JSON Analysis (Standalone Mode)**: Zero-dependency Python 3.11+ standard-library analyzer ([scripts/standalone_analyze.py](scripts/standalone_analyze.py)) that validates OHLCV data, checks candle completeness, computes SMA, EMA, RSI, MACD, ATR, ADX, and Bollinger Bands, evaluates 6 strategy families, and outputs structured JSON plus a 15-section report.
- **Combined Analysis**: Independently compares chart screenshots against uploaded OHLCV datasets across 9 dimensions without forcing agreement—defaulting to `NO_TRADE` and clearing actionable trade parameters when conflicts or insufficient visual evidence occur.
- **Optional Full Python & MCP Runtime (`src/trademind/`)**: Multi-market data/news/calendar adapters, causal historical backtesting, walk-forward validation, paper trading, manual proposal approval (`PENDING_REVIEW` → `APPROVED`), and sandbox broker adapters.

---

## 2. Supported Five Markets

| Market | Canonical Key | Session & Volume Notes | Sizing Rules in Standalone Mode |
| :--- | :--- | :--- | :--- |
| **Cryptocurrency** | `crypto` | 24/7 continuous; exchange-specific candles | Base units (`risk_amount / stop_distance`) when equity & risk % are provided |
| **Forex** | `forex` | Sun 22:00 – Fri 22:00 UTC; weekend gaps expected; tick volume unreliable | Computes `stop_distance_pips`; lots computed **only** when `pip_value_per_lot` is supplied |
| **Stocks / Equities** | `equity` | Exchange hours; overnight/holiday gaps expected; verify corporate actions | Shares (`risk_amount / stop_distance`) when equity & risk % are provided |
| **Indices** | `index` | Cash index vs. CFD/ETF/futures distinction; cash volume unreliable | Contracts computed **only** when `contract_multiplier` / `tick_value` is supplied |
| **Commodities** | `commodity` | Spot vs. futures vs. CFD distinction; daily maintenance & expiry/rollover risk | Contracts computed **only** when `contract_multiplier` / `tick_value` is supplied |

See [Supported Markets](docs/SUPPORTED_MARKETS.md) for full details.

---

## 3. Analysis Modes & Decision Logic

### Screenshot Analysis
Upload a chart screenshot (PNG/JPG/WebP). TradeMind inspects visible market structure, support/resistance, and plotted indicators, estimates entry/stop/target areas, and discloses unreadable labels or missing indicators. Visual estimates are never presented as exact quantitative calculations.

### Quantitative CSV/JSON Analysis
Upload an OHLCV `.csv` or `.json` dataset (sample datasets are in [examples/sample_btcusdt_1h.csv](examples/sample_btcusdt_1h.csv) and [examples/sample_eurusd_1h.csv](examples/sample_eurusd_1h.csv)). TradeMind validates prices, volume, duplicates, and candle completeness, calculates indicators, evaluates 6 strategies (`trend_following`, `pullback_trading`, `range_trading`, `volatility_breakout`, `momentum_continuation`, `mean_reversion`), and produces JSON + a 15-section report.

### Combined Analysis
Upload both a chart screenshot and an OHLCV CSV/JSON file. Both analyses run independently and are compared across symbol, timeframe, trend, structure, momentum, S/R, indicators, strategy direction, entry, stop-loss, and R:R. If symbols or timeframes mismatch, if directions disagree, or if visual evidence is missing/unreadable, the final decision becomes `NO_TRADE` with all actionable levels cleared (`Entry = None`, `Stop Loss = None`, `Targets = None`, `Position Size = None`), while preserving rejected candidate parameters separately for audit.

### `BUY`, `SELL`, and `NO_TRADE`
- **`BUY` / `SELL`**: Emitted only when data validation passes, an eligible strategy confirms with `R:R >= 1.5`, and (in Combined mode) visual and quantitative directions do not conflict.
- **`NO_TRADE`**: A first-class outcome whenever data is invalid/corrupt, `< 30` bars are available, strategies conflict or fail conditions, `R:R < 1.5`, or visual and quantitative analyses conflict.

### Risk Management
- **Standalone Skill (`scripts/standalone_analyze.py`)**: Enforces mandatory stop-loss (`1.5 * ATR(14)`), positive finite target/stop checks, and configurable `--min-rr` (default `1.5`; default `tp1` is constructed at `1.5R`, and `--min-rr > 1.5` rejects `1.5R` setups). Separates `theoretical_position_size` from `broker_order_quantity` (`quantity_step`) and never invents pip values, contract multipliers, tick values, currency conversion rates, or leverage.
- **Full Python Engine (`src/trademind/`)**: Adds portfolio daily loss limits, max drawdown circuit breakers, Tier-1 macro event blackouts, manual approval (`PENDING_REVIEW` → `APPROVED`), paper/sandbox execution, and walk-forward backtesting.

---

## 4. Downloadable Skill & Runtime Requirements

Clearly distinguish these three runtime layers:

1. **A. Claude Skill ZIP Installation**:
   - Uploading the Skill ZIP (`trademind-ai-skill.zip`) installs `SKILL.md`, `knowledge/`, `rules/`, `references/`, and bundles `scripts/standalone_analyze.py`.
   - **Important**: Uploading the ZIP alone installs Skill instructions and files—it does **not** automatically enable Python execution unless Code Execution is enabled in your Claude environment.
2. **B. Claude Code Execution (Offline Quantitative Mode — Untested in Hosted Claude.ai)**:
   - When **Code execution and file creation** is enabled in a supported Claude environment, Claude is instructed to run the bundled standard-library-only `scripts/standalone_analyze.py` on user-uploaded CSV/JSON files without requiring MCP, cloud hosting, API keys, or a local Python installation.
   - Standard Claude Web code-execution containers have **no outbound internet access by default**, so live market quotes, news, and macro calendars are not fetched in standalone Claude Web.
   - *Verification note*: `scripts/standalone_analyze.py` is verified locally in isolated `python -I` mode; live hosted Claude.ai execution has **not** yet been tested.
3. **C. Optional Local Python / MCP Runtime**:
   - Required only if you want live market-data fetching (Binance, CoinGecko, Finnhub, FMP, Alpha Vantage), live financial news/economic calendars, persistent local `data/` paper trading, historical backtesting, walk-forward validation, or sandbox broker adapters.

---

## 5. Installation Instructions

### Option 1 — Downloadable Claude Skill (No Local Python Required)
1. Download the Skill ZIP (`trademind-ai-skill.zip`) from the **GitHub Releases** page of this repository (or build it locally from source using `scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip`).
2. In **Claude.ai**, open **Settings → Capabilities** and enable **Code execution and file creation** (required for CSV/JSON script execution; screenshot analysis works without it).
3. Open **Customize → Skills → Upload skill** and upload `trademind-ai-skill.zip`.
4. See [Installation Guide](docs/INSTALLATION.md) and [User Guide](docs/USER_GUIDE.md) for step-by-step usage examples.

### Option 2 — Local Python Runtime & MCP Server (Optional)
Requires Python 3.11+:

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install the Python runtime (add [mcp] for MCP server, [dev] for tests/lint)
pip install -e ".[mcp,dev]"

# 3. Copy .env.example to .env and configure only the providers you need
Copy-Item .env.example .env

# 4. Verify provider health or run local CLI / MCP server
.\.venv\Scripts\python.exe -m trademind doctor
.\.venv\Scripts\python.exe -m trademind.mcp.server
```

To build and validate the portable Skill ZIP locally:

```powershell
.\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
.\.venv\Scripts\python.exe scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip
```

---

## 6. Limitations

- **No Live Data in Standalone Claude Web**: Outbound internet access is disabled by default in Claude's code-execution sandbox; upload OHLCV CSV/JSON exports for offline quantitative analysis.
- **No Financial Advice or Profitability Guarantee**: Analytical scores measure multi-factor indicator alignment, not historical win probability or guaranteed returns.
- **Verified Host Boundary**: Automated local tests (`251 passed, 3 skipped` without optional `[mcp]` extra; `252 passed, 2 skipped` with `[mcp]` installed, out of `254` collected), `python -I` isolated ZIP execution, static checks, and secret scans pass locally; live Claude.ai UI upload and hosted container execution have **not** been tested.
- **External Provider Tests**: Live API and broker sandbox integration suites require `TRADEMIND_RUN_LIVE_TESTS=1` and valid test credentials.

See [Limitations](docs/LIMITATIONS.md) for the complete list.

---

## 7. Documentation

### User Documentation
- [Installation Guide](docs/INSTALLATION.md) — Claude Skill upload, platform paths, and local setup
- [User Guide](docs/USER_GUIDE.md) — Screenshot, CSV/JSON, Combined, and `NO_TRADE` examples
- [Dual-Mode Analysis](docs/DUAL_MODE_ANALYSIS.md) — Mode routing, provenance tags, and 15-section report
- [Supported Markets](docs/SUPPORTED_MARKETS.md) — Crypto, Forex, Stocks, Indices, and Commodities rules
- [Limitations](docs/LIMITATIONS.md) — Runtime, data, and risk boundaries
- [Quickstart](docs/QUICKSTART.md) — Fast local CLI walkthrough

### Developer & Runtime Documentation
- [Architecture](docs/ARCHITECTURE.md) | [Skill Architecture & Invocation](docs/SKILL_ARCHITECTURE_AND_INVOCATION.md) | [Claude Skill Packaging](docs/CLAUDE_SKILL_PACKAGING.md)
- [Runtime Installation & Tools](docs/RUNTIME_INSTALLATION_AND_TOOLS.md) | [MCP Tool Interface](docs/MCP_TOOL_INTERFACE.md) | [API Setup](docs/API_SETUP.md)
- [Trading Knowledge Guide](docs/TRADING_KNOWLEDGE_GUIDE.md) | [Risk Management](docs/RISK_MANAGEMENT.md) | [Signal Format](docs/SIGNAL_FORMAT.md)
- [Paper Trading Guide](docs/PAPER_TRADING_GUIDE.md) | [Approval Workflow](docs/APPROVAL_WORKFLOW_GUIDE.md) | [Sandbox Integration](docs/SANDBOX_INTEGRATION_GUIDE.md)
- [Research & Backtesting](docs/RESEARCH_AND_BACKTESTING.md) | [Recovery & Backups](docs/RECOVERY_AND_BACKUPS.md)

---

## 8. Source Repository, Security & Governance

- **Source Repository**: [https://github.com/shaheerkhan0012345-dotcom/Trade-Mind-AI](https://github.com/shaheerkhan0012345-dotcom/Trade-Mind-AI)
- **Security**: Never commit `.env` or credentials; run `python scripts/secret_scan.py --root .` before publishing. See [SECURITY.md](SECURITY.md).
- **Contributing & License**: [CONTRIBUTING.md](CONTRIBUTING.md) | [CHANGELOG.md](CHANGELOG.md) | [MIT License](LICENSE)
