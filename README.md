# TradeMind AI (`v0.1.0`)

**Open-Source Conversational AI Trading Intelligence Skill & Python Engine**

TradeMind AI is a portable, three-layer AI trading intelligence skill backed by a Python quantitative analysis, backtesting, and paper/sandbox execution engine. It is **not** a website, dashboard, or GUI application—it works directly through AI assistants (Claude, Codex, Antigravity, Gemini CLI), MCP, and the CLI.

> [!WARNING]
> TradeMind AI is an educational, research, and simulation framework. It is **not** financial advice and does **not** guarantee profitable signals.
> Live trading is **disabled by default** (`TRADEMIND_EXECUTION__MODE=paper`, `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`).

---

## 1. What TradeMind AI Does & Main Capabilities

- **Standalone Dual-Mode & Combined Claude Skill (`dist/trademind-ai-skill.zip`, `scripts/standalone_analyze.py`)**:
  - Works in Claude without MCP, external servers, API keys, or local Python installation:
    - **Screenshot Mode (Visual)**: Upload a chart screenshot for visual structure, S/R, indicator, and arithmetic R:R analysis.
    - **Quantitative Mode (CSV/JSON)**: Upload OHLCV CSV/JSON (see `examples/sample_btcusdt_1h.csv`, `examples/sample_eurusd_1h.csv`) and Claude runs the stdlib-only `scripts/standalone_analyze.py` across all 5 markets.
    - **Combined Mode**: Upload both a chart screenshot and OHLCV CSV/JSON for independent comparison and `NO_TRADE` conflict protection.
- **25-Module Trading Knowledge Base (`knowledge/`, `rules/`)**: Researched Markdown modules covering market fundamentals, crypto, forex, equities/indices/commodities, price action, indicators, SMC, order flow, macro news, strategies, risk management, quantitative backtesting, and regulations.
- **Multi-Market Intelligence Engine (`src/trademind/intelligence/`)**:
  - Technical indicators (`IndicatorEngine`), causal market structure (`AdvancedMarketStructureAnalyzer`), liquidity & S/R (`LiquiditySRAnalyzer`), contextual price action & FVGs (`AdvancedPriceActionAnalyzer`), and multi-timeframe confluence (`MultiTimeframeConfluenceEngine`).
  - Multi-feature `MarketRegimeDetector`, `ADVANCED_STRATEGY_REGISTRY`, and 14-stage `UnifiedIntelligencePipeline` emitting `BUY`, `SELL`, or `NO_TRADE` with `ExplainableDecisionBreakdown` and `ReproducibilitySnapshot`.
- **Manual Approval & Execution Safety (`src/trademind/execution/`)**:
  - `ApprovalWorkflowStore` (`PENDING_REVIEW` -> `APPROVED`/`REJECTED`/`CANCELLED` -> `ExecutionGate` -> `PaperTradingEngine` or configured sandbox adapter).
  - Centralized secret redaction (`src/trademind/core/security.py`), atomic JSON persistence & SHA-256 `BackupManager` (`src/trademind/core/persistence.py`), and `RetryPolicy`/`RateLimiter`/`ProviderCircuitBreaker` (`src/trademind/core/resilience.py`).
- **Backtesting & Research (`src/trademind/execution/backtest/`)**:
  - Causal `HistoricalBacktestRunner` (market/limit/stop/stop-limit fills, fees, slippage, financing, conservative SL-first ordering), `PerformanceAnalyticsEngine`, `WalkForwardValidator`, `StrategyResearchEngine` (grid/random search, Monte Carlo resampling), and `UnifiedResearchWorkflow` with `QualificationPolicy` (never auto-promotes strategies).

---

## 2. Supported Markets & Actual Limitations

| Market | Supported Timeframes (`MARKET_PROFILES`) | Notes & Limitations |
| :--- | :--- | :--- |
| **Crypto** | `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`, `1w` | 24/7 continuous; CoinGecko `/ohlc` omits volume (`0.0`). |
| **Forex** | `1h`, `4h`, `1d`, `1w` | Weekend gaps expected; decentralized tick volume unreliable by default. |
| **Equities (`equity`)** | `1h`, `4h`, `1d`, `1w` | Exchange sessions; verify corporate-action adjustments externally. |
| **Indices (`index`)** | `1h`, `4h`, `1d`, `1w` | Flagged `directly_tradable=False` (cash index reference series); volume unreliable. |
| **Commodities (`commodity`)** | `1d`, `1w` | Spot vs. futures contract multipliers must be configured via `InstrumentConstraints`. |

---

## 3. System Architecture

| Layer | Location | Responsibility |
| :--- | :--- | :--- |
| **Layer 1: Knowledge Skill** | `SKILL.md`, `knowledge/`, `rules/` | Portable Agent Skills instructions, 25 knowledge modules, and rulebooks |
| **Layer 2: Intelligence Engine** | `src/trademind/intelligence/` | Data normalization, news/calendar, indicators, structure/liquidity/PA/MTF, strategies, signals, `SkillEngineInterface` (`17` tools) |
| **Layer 3: Execution & Research** | `src/trademind/execution/` | Paper trading, manual approval, `ExecutionGate`, sandbox adapters, monitoring, backtesting, walk-forward, research |
| **Tool & CLI Interface** | `src/trademind/mcp/`, `src/trademind/cli.py` | `TradeMindToolInterface` (`28` tools), `MCPServer`/`FastMCP` (`trademind.mcp.server`), CLI (`python -m trademind`) |

---

## 4. Installation & Python Environment Setup (Windows PowerShell)

```powershell
# 1. Create and activate a Python 3.11+ virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install the Python runtime (add [mcp] for MCP server, [dev] for tests/lint)
pip install -e ".[mcp,dev]"

# 3. Run guided first-time setup (creates .env from .env.example, initializes data/)
.\.venv\Scripts\python.exe scripts/setup_trademind.py
```

---

## 5. API Configuration

Copy `.env.example` to `.env` (never commit `.env`) and set only the providers you intend to use:

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
TRADEMIND_MARKET_DATA__PROVIDER=binance
TRADEMIND_NEWS__PROVIDER=official_rss
```

Public Binance, CoinGecko, and official RSS adapters require no API key. Optional key-gated providers (Finnhub, Alpha Vantage, FMP, NewsAPI, MarketNewsAPI, FRED, Trading Economics, Alpaca Paper, Binance Spot Testnet) report `NOT_CONFIGURED` until keys are added to `.env`. See [API Setup](docs/API_SETUP.md) and [User Guide](docs/USER_GUIDE.md).

---

## 6. MCP Setup & Portable Claude Skill Installation

- **Portable Skill ZIP (Claude.ai)**:
  ```powershell
  .\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
  .\.venv\Scripts\python.exe scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip
  ```
  Upload `dist/trademind-ai-skill.zip` in **Claude.ai -> Customize -> Skills -> Upload skill**. Uploading the ZIP alone installs Markdown knowledge/instructions only; live Python execution requires a connected MCP server or local Claude Code runtime.
- **Claude Code / Codex / Antigravity / Gemini CLI**:
  ```powershell
  .\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope project
  ```
- **MCP Server (`mcp>=2.0` `MCPServer` or `mcp<2` `FastMCP`)**:
  ```powershell
  .\.venv\Scripts\python.exe -m trademind.mcp.server
  ```
  See [Claude Skill Packaging](docs/CLAUDE_SKILL_PACKAGING.md), [Runtime & Tools](docs/RUNTIME_INSTALLATION_AND_TOOLS.md), and [MCP Tool Interface](docs/MCP_TOOL_INTERFACE.md).

---

## 7. Paper Trading, Manual Approval, Backtesting & Sandbox Workflows

- **Analyze & Paper Trade**:
  ```powershell
  .\.venv\Scripts\python.exe -m trademind doctor
  .\.venv\Scripts\python.exe -m trademind analyze --symbol BTCUSDT --market crypto --timeframe 1h
  .\.venv\Scripts\python.exe -m trademind paper --symbol BTCUSDT --market crypto --timeframe 1h --cycles 1
  .\.venv\Scripts\python.exe -m trademind performance
  ```
- **Manual Signal Approval**: Valid `BUY`/`SELL` proposals enter `PENDING_REVIEW` in `ApprovalWorkflowStore` and require explicit approval matching the exact `signal_id` and `proposed_order` SHA-256 hash before `ExecutionGate` routes them to `PaperTradingEngine` or a sandbox adapter. `NO_TRADE` signals never enter the approval lifecycle. See [Approval Workflow](docs/APPROVAL_WORKFLOW_GUIDE.md).
- **Backtesting & Research**: See [Research & Backtesting](docs/RESEARCH_AND_BACKTESTING.md).
- **Sandbox Integration**: Configure `TRADEMIND_EXECUTION__SANDBOX_ENABLED=true` with paper/testnet credentials only. Production endpoints (such as `https://api.alpaca.markets` when `paper=True`) are rejected. See [Sandbox Integration Guide](docs/SANDBOX_INTEGRATION_GUIDE.md).

---

## 8. Testing

```powershell
.\.venv\Scripts\ruff.exe format --check src tests scripts
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\mypy.exe src
.\.venv\Scripts\pytest.exe -q
```

Live external provider and broker sandbox integration suites (`tests/integration/test_live_providers.py`, `tests/integration/test_phase17_6_sandbox_e2e.py`) are skipped unless `TRADEMIND_RUN_LIVE_TESTS=1` and valid test credentials are set.

---

## 9. Security, Recovery & Known Limitations

- **Security**: Secrets are redacted via `src/trademind/core/security.py` across logs, exceptions, and tool error envelopes. Report vulnerabilities per [SECURITY.md](SECURITY.md).
- **Backup & Recovery**: Use `BackupManager` per [Recovery & Backups](docs/RECOVERY_AND_BACKUPS.md).
- **Known Limitations**:
  - Key-gated external data/news/calendar providers and broker sandbox adapters are mock-tested unless `TRADEMIND_RUN_LIVE_TESTS=1` is run with valid credentials.
  - Interactive Claude.ai UI upload and Claude Desktop host attachment have not been tested in a live Claude host.
  - OHLCV liquidity/sweep/order-block detection and backtest spread/slippage are model estimates rather than live order-book depth.
  - AlphaVantage and FMP `fetch_ohlcv` adapters currently implement `D1` daily bars only.

---

## Documentation & Governance

- **Guides**: [User Guide](docs/USER_GUIDE.md) | [Quickstart](docs/QUICKSTART.md) | [Installation](docs/INSTALLATION.md) | [Dual-Mode Analysis](docs/DUAL_MODE_ANALYSIS.md) | [Supported Markets](docs/SUPPORTED_MARKETS.md) | [Limitations](docs/LIMITATIONS.md) | [Runtime & Tools](docs/RUNTIME_INSTALLATION_AND_TOOLS.md) | [Architecture](docs/ARCHITECTURE.md)
- **Trading & Risk**: [Trading Knowledge Guide](docs/TRADING_KNOWLEDGE_GUIDE.md) | [Risk Management](docs/RISK_MANAGEMENT.md) | [Signal Format](docs/SIGNAL_FORMAT.md) | [Paper Trading Guide](docs/PAPER_TRADING_GUIDE.md) | [Research & Backtesting](docs/RESEARCH_AND_BACKTESTING.md)
- **Project**: [Security](SECURITY.md) | [Contributing](CONTRIBUTING.md) | [Changelog](CHANGELOG.md) | [MIT License](LICENSE)
