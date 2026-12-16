# TradeMind AI Platform Compatibility & Integration Guide

TradeMind AI is a portable conversational trading skill backed by a Python 3.11+ Intelligence Engine and Paper Execution Layer. It is **not** a web dashboard or standalone GUI.

---

## 1. Platform Compatibility Matrix

| Platform | Skill Packaging / Path | Tool Invocation Method | Python Runtime | MCP Support | Verification Status |
|---|---|---|---|---|---|
| **Claude.ai** | ZIP archive (`dist/trademind-ai-skill.zip`) with root `trademind-ai/SKILL.md` | Upload ZIP (`Customize -> Skills -> + Create skill -> Upload a skill`); offline `scripts/standalone_analyze.py` if Code Execution enabled; external MCP if configured | Stdlib-only `scripts/standalone_analyze.py` bundled in ZIP (verified locally via `python -I`); live Python/engine requires external MCP host | Optional external MCP connector | **PARTIALLY VERIFIED** (ZIP build, schema, and `python -I` extraction verified locally; live Claude.ai UI upload & hosted container execution **NOT TESTED**) |
| **Claude Code** | `.claude/skills/trademind-ai/SKILL.md` (project) or `~/.claude/skills/trademind-ai/SKILL.md` (global) | Local CLI (`python -m trademind ...`) or stdio MCP (`python -m trademind.mcp.server`) | Python 3.11+ in `.venv` | Yes (`FastMCP` stdio) | **PARTIALLY VERIFIED** (folder install, CLI, and stub MCP registration verified; live Claude Code host not tested) |
| **OpenAI Codex / ChatGPT Codex** | `.agents/skills/trademind-ai/SKILL.md` or `~/.agents/skills/trademind-ai/SKILL.md` | Local CLI or MCP where supported | Python 3.11+ in `.venv` | Host-dependent | **PARTIALLY VERIFIED** (`install_skill.py --platform codex` verified; live Codex host not tested) |
| **Google Antigravity** | `.gemini/skills/trademind-ai/SKILL.md` or `~/.gemini/skills/trademind-ai/SKILL.md` | Local CLI (`python -m trademind ...`) or MCP | Python 3.11+ in `.venv` | Yes | **PARTIALLY VERIFIED** (`install_skill.py --platform antigravity` verified) |
| **Gemini CLI** | `.gemini/skills/trademind-ai/SKILL.md` or `~/.gemini/skills/trademind-ai/SKILL.md` | Local CLI (`python -m trademind ...`) or MCP | Python 3.11+ in `.venv` | Host-dependent | **PARTIALLY VERIFIED** (`install_skill.py --platform gemini-cli` verified; live Gemini CLI host not tested) |

---

## 2. Exact Installation Instructions (Windows PowerShell)

```powershell
# 1. Create and activate Python 3.11+ virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install TradeMind AI with dev and optional MCP dependencies
.\.venv\Scripts\python.exe -m pip install -e ".[dev,mcp]"

# 3. Configure safe paper-mode environment
Copy-Item .env.example .env

# 4. Build and validate the Claude.ai skill ZIP
.\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
.\.venv\Scripts\python.exe scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip

# 5. Or install directly into Claude Code / Codex / Antigravity / Gemini CLI
.\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope project
.\.venv\Scripts\python.exe scripts/install_skill.py --platform all --scope project
```

Mandatory safety defaults in `.env`:

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
```

---

## 3. Example Conversational Prompts

- `"Analyze BTCUSDT on the 1-hour timeframe."`
- `"Analyze EURUSD on the 4-hour timeframe."`
- `"Why did TradeMind AI generate NO_TRADE?"`
- `"Show my paper positions."`
- `"Compare BTC and ETH."`
- `"Generate signal for BTCUSDT on 1h."`

---

## 4. Security Verification & Boundaries

- **No secrets in ZIP**: `scripts/install_skill.py` explicitly excludes `.env`, `.env.*` (other than `.env.example`), `.venv`, `__pycache__`, `.pyc`, `.git`, and caches.
- **No arbitrary command execution**: `TradeMindToolInterface` exposes only 19 allowlisted read/paper operations and rejects shell/script injection tokens.
- **No risk or approval bypass**: `NO_TRADE` signals never create executable proposals; ambiguous phrases like `"looks good"` never set `explicit_approval=True`; live execution remains disabled by default.

---

## 5. Troubleshooting

- **`mcp` package missing**: Install with `pip install -e ".[mcp]"` before running `python -m trademind.mcp.server`.
- **Provider shows `NOT_CONFIGURED`**: Public Binance, CoinGecko, and official RSS work without keys; Finnhub, Alpha Vantage, FMP, NewsAPI, MarketNewsAPI, FRED, and Trading Economics require API keys in `.env`.
- **Live provider tests skipped**: Set `TRADEMIND_RUN_LIVE_TESTS=1` only when intentionally testing live public/configured endpoints.
