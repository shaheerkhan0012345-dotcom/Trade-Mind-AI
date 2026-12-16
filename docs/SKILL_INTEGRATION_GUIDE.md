# TradeMind AI — Conversational AI Skill Integration Guide (Phase 14.2)

## 1. Platform Compatibility Matrix

| Platform | Skill Path | Python CLI / Engine | MCP Tools | Verified Status | Limitations |
|---|---|---|---|---|---|
| **Google Antigravity** | `.gemini/skills/trademind-ai` | Yes | Optional (`.[mcp]`) | **Verified** (`install_skill.py`, CLI) | `FastMCP` server requires `pip install -e ".[mcp]"` |
| **Claude Code** | `.claude/skills/trademind-ai` | Yes | Optional (`.[mcp]`) | **Verified** (`install_skill.py` packaging) | Runtime discovery depends on local Claude Code install |
| **OpenAI Codex** | `.agents/skills/trademind-ai` | Yes | Optional (`.[mcp]`) | **Verified** (`install_skill.py` packaging) | Runtime discovery depends on local Codex install |
| **Gemini CLI** | `.gemini/skills/trademind-ai` | Yes | Optional (`.[mcp]`) | **Verified** (`install_skill.py` packaging) | Runtime discovery depends on local Gemini CLI install |
| **Claude.ai (Web/Desktop ZIP)** | ZIP (`--package-zip`) | **Offline stdlib script (`scripts/standalone_analyze.py`) if Code Execution enabled** | **No** (unless external MCP host) | **Locally Packaged** (`validate_skill_package`; hosted Claude.ai **UNTESTED**) | Screenshot & offline CSV/JSON via Code Execution (untested in live Claude.ai); live market data/paper trading require external runtime |

## 2. Installation & Packaging

```powershell
# Install Python engine
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Install skill into project or global folder
.\.venv\Scripts\python.exe scripts/install_skill.py --platform antigravity --scope project
.\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope project
.\.venv\Scripts\python.exe scripts/install_skill.py --platform codex --scope project
.\.venv\Scripts\python.exe scripts/install_skill.py --platform gemini-cli --scope project

# Package Layer 1 ZIP for Claude.ai
.\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
```

## 3. Conversational Skill Invocation Examples

```powershell
python -m trademind skill --query "Analyze Bitcoin."
python -m trademind skill --query "Analyze BTCUSDT on the 15-minute timeframe."
python -m trademind skill --query "Compare BTC and ETH."
python -m trademind skill --query "Find trading opportunities in forex." --offline
python -m trademind skill --query "Analyze gold." --offline
python -m trademind skill --query "Explain why the latest signal is NO_TRADE." --state-dir data --offline
python -m trademind skill --query "Show my current paper positions." --state-dir data --offline
python -m trademind skill --query "Explain the risks of this proposed trade." --state-dir data --offline
```

## 4. Available Tools (`TradeMindMCPTools`)
- Read-only market/news/analysis: `get_market_price`, `get_historical_candles`, `get_market_overview`, `search_financial_news`, `get_economic_calendar`, `get_asset_information`, `calculate_indicators`, `analyze_market`.
- Strategy, signal & paper inspection: `evaluate_strategies_and_signal` (11-section response), `get_paper_portfolio`, `get_performance_summary`.
- Simulated paper execution (CLI / explicit call only, not exposed on read-only `FastMCP` server): `execute_paper_signal`.

## 5. Security & Execution Boundaries
- `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` are preserved.
- Conversational text never authorizes live trading or bypasses `RiskManagementEngine`.
- All tool symbols, timeframes, markets, and risk parameters are validated in Python before execution.
