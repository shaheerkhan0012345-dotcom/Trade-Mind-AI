# TradeMind AI — Skill Architecture & Invocation Audit (Phase 15.1)

## 1. Component Invocation Audit

| Component | Path | Directly Invocable by Claude/AI? | How It Is Invoked |
|---|---|---|---|
| Skill Definition & 25 Knowledge Modules | `SKILL.md`, `knowledge/`, `rules/` | **Yes (Markdown)** | Loaded directly by Agent Skills platforms (`Claude Code`, `Codex`, `Antigravity`, `Gemini CLI`, `Claude.ai` ZIP) |
| Conversational CLI | `src/trademind/cli.py` | **Yes (via Shell/CLI tool)** | `python -m trademind skill --query "..."`, `analyze`, `doctor`, `news`, `paper`, `performance` |
| Standardized Skill Engine Interface | `src/trademind/intelligence/skill_interface.py` | **Yes (via Python / CLI)** | `SkillEngineInterface.dispatch(...)` returning `SkillToolResponse` |
| MCP Tool Wrappers | `src/trademind/mcp/tools.py`, `server.py` | **Optional (requires `.[mcp]`)** | `python -m trademind.mcp.server` (requires `pip install -e ".[mcp]"`) |
| Internal Engine Modules | `src/trademind/intelligence/*`, `execution/*` | **No (library modules)** | Invoked through `SkillEngineInterface`, `TradeMindMCPTools`, or `cli.py` — never called directly by `Claude.ai` web ZIP |

## 2. Portable Skill Architecture
1. **Portable Trading Knowledge**: `SKILL.md`, `knowledge/01_*.md`–`25_*.md`, `rules/`.
2. **Core Python Engine**: `src/trademind/intelligence/` & `src/trademind/execution/`.
3. **Platform-Specific Metadata & Installer**: `SKILL.md` frontmatter (`agentskills.io`) + `scripts/install_skill.py` (`claude`, `codex`, `antigravity`, `gemini-cli`, `--package-zip`).
4. **Tool Integration Adapters**: `SkillEngineInterface` (`SkillToolResponse`), `TradeMindMCPTools`, and `trademind` CLI.

## 3. Exposed Engine Functions (`SkillEngineInterface.ALLOWED_TOOLS`)
1. `identify_market`
2. `resolve_symbol`
3. `get_market_data`
4. `get_news`
5. `get_economic_calendar`
6. `run_technical_analysis`
7. `evaluate_strategies`
8. `calculate_risk`
9. `generate_signal`
10. `explain_signal`
11. `get_paper_account`
12. `get_positions`
13. `get_performance_report`

Every call returns `SkillToolResponse`:
`success`, `tool_name`, `requested_instrument`, `resolved_instrument`, `market_category`, `data_timestamp`, `data_freshness`, `result`, `warnings`, `error`.

## 4. Security Boundaries
- Unknown tools passed to `SkillEngineInterface.dispatch()` are rejected (`DisallowedToolError`), preventing arbitrary command execution.
- All symbols, timeframes, markets, and risk parameters are validated in Python.
- `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` remain enforced.
