# Claude Skill Packaging & Installation Guide

This guide explains how TradeMind AI is packaged for **Claude.ai** (ZIP upload) and **Claude Code** (project or user skill directory), and how the portable Markdown skill connects to the local Python Intelligence Engine.

---

## 1. Official Claude Skill Packaging Rules

TradeMind AI follows the [Agent Skills](https://agentskills.io) and Claude skill packaging specification:

1. **Root Wrapper Directory**: A skill `.zip` archive must wrap all files inside a single top-level directory matching the skill `name` (`trademind-ai/SKILL.md`), **not** `SKILL.md` at the root of the archive.
2. **YAML Frontmatter Constraints** in `SKILL.md`:
   - `name`: lowercase `[a-z0-9-]`, max 64 characters, must not contain `claude` or `anthropic` (`trademind-ai`).
   - `description`: max 1024 characters, describing capabilities and when to invoke the skill.
   - `compatibility`: max 500 characters, stating Python 3.11+ engine requirements vs. dependency-free Markdown knowledge usage.
3. **Excluded Files**: No `.env` secrets, `.venv`, `__pycache__`, `.pyc`, `.git`, or test/lint caches may be included in the ZIP.

---

## 2. Package Contents

Running `scripts/install_skill.py --package-zip` produces a ZIP with this structure:

```text
trademind-ai/
├── SKILL.md
├── knowledge/                  # 25 modular trading knowledge files (01..25)
├── rules/                      # Analysis, signal, risk, and execution safety rules
├── references/
│   ├── INSTALLATION.md
│   ├── SKILL_INTEGRATION_GUIDE.md
│   └── SKILL_ARCHITECTURE_AND_INVOCATION.md
└── assets/
    └── .env.example
```

---

## 3. Build and Validate the Claude.ai ZIP

### Windows PowerShell

```powershell
.\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
.\.venv\Scripts\python.exe scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip
```

### macOS / Linux

```bash
python3 scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
python3 scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip
```

`--package-zip` automatically runs `validate_skill_package()` after creating the archive and exits non-zero if any structural, frontmatter, reference, or secret-exclusion check fails.

---

## 4. Install the Skill

### Option A: Claude.ai (ZIP Upload)

1. Generate `dist/trademind-ai-skill.zip` using the command above.
2. In Claude.ai, open **Customize -> Skills -> + Create skill -> Upload a skill**.
3. Upload `dist/trademind-ai-skill.zip`.

> **Important**: Uploading the ZIP installs the knowledge base, rules, workflow instructions, and the stdlib-only `scripts/standalone_analyze.py` script. It does **not** automatically enable Python execution unless Code Execution is enabled in your Claude environment (and hosted Claude.ai execution is **untested**; `standalone_analyze.py` is verified locally in isolated `python -I` mode). Live/paper market analysis and MCP tools require either a local Claude Code environment or a connected local Python/MCP runtime.

### Option B: Claude Code (Project or Global Skill Directory)

**Windows PowerShell:**

```powershell
# Project-local (.claude/skills/trademind-ai)
.\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope project

# Global user directory (~/.claude/skills/trademind-ai)
.\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope global
```

**macOS / Linux:**

```bash
python3 scripts/install_skill.py --platform claude --scope project
```

---

## 5. Runtime Integration (Python Engine & MCP)

Loading `SKILL.md` alone does **not** install Python dependencies or configure API keys. To run the Intelligence Engine and Paper Execution Layer locally:

### 5.1 Python Environment (Python 3.11+)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,mcp]"
Copy-Item .env.example .env
```

Keep paper-only safety defaults in `.env`:

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
```

### 5.2 CLI Workflow (Claude Code / Local Shell)

```powershell
python -m trademind doctor
python -m trademind analyze --symbol BTCUSDT --market crypto --timeframe 1h
python -m trademind paper --symbol BTCUSDT --market crypto --timeframe 1h --cycles 1
```

### 5.3 MCP Tool Server (Optional)

If your Claude host supports local stdio MCP servers, expose TradeMind tools (`get_market_price`, `get_historical_candles`, `search_financial_news`, `get_economic_calendar`, `analyze_market`, `calculate_indicators`, etc.) using the `trademind.mcp` server module after installing the `mcp` extra (`pip install -e ".[mcp]"`).

---

## 6. Troubleshooting

- **`validate_skill_package` reports missing root wrapper**: Ensure you used `scripts/install_skill.py --package-zip` rather than zipping files directly from the repository root.
- **`trademind` command not found**: Activate `.venv` or invoke via `.\.venv\Scripts\python.exe -m trademind`.
- **Provider shows `NOT_CONFIGURED`**: Public providers (Binance, CoinGecko, official RSS) work without keys; Finnhub, Alpha Vantage, FMP, NewsAPI, MarketNewsAPI, and Trading Economics require keys in `.env`.
- **Verification Scope**: Local ZIP creation, archive validation, frontmatter checks, and Python CLI/unit tests are verified in this repository; end-to-end UI upload and runtime invocation inside Claude.ai / Claude Code must be verified in your own Claude host session.
