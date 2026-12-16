# Installing TradeMind AI Across AI Platforms

TradeMind AI follows the open **Agent Skills** specification
([agentskills.io](https://agentskills.io)). Because each AI coding assistant
discovers skills from different project and global directories, use the
instructions below for your platform.

---

## Supported Skill Paths by Platform

| Platform | Project-Level Path | Global / User-Level Path |
| :--- | :--- | :--- |
| **Claude Code** | `.claude/skills/trademind-ai/SKILL.md` | `~/.claude/skills/trademind-ai/SKILL.md` |
| **OpenAI Codex / ChatGPT Codex** | `.agents/skills/trademind-ai/SKILL.md` | `~/.agents/skills/trademind-ai/SKILL.md` |
| **Google Antigravity** | `.gemini/skills/trademind-ai/SKILL.md` or `.agents/skills/trademind-ai/SKILL.md` | `~/.gemini/skills/trademind-ai/SKILL.md` or `~/.agents/skills/trademind-ai/SKILL.md` |
| **Gemini CLI** | `.gemini/skills/trademind-ai/SKILL.md` or `.agents/skills/trademind-ai/SKILL.md` | `~/.gemini/skills/trademind-ai/SKILL.md` |

---

## Claude.ai Standalone Upload (No Local Python Required)

1. In Claude.ai, open **Settings > Capabilities > Skills** (ensure **Code execution and file creation** is enabled).
2. Upload `dist/trademind-ai-skill.zip` (or `dist/trademind-ai-skill-0.1.0.zip`).
3. Start a conversation:
   - **Chart Screenshot**: Upload a chart image (PNG/JPG/WebP) to run Visual Analysis.
   - **OHLCV CSV / JSON**: Upload a historical OHLCV `.csv` or `.json` file (e.g., TradingView/exchange export) to run `scripts/standalone_analyze.py` across `crypto`, `forex`, `stocks`/`equity`, `indices`/`index`, or `commodities`/`commodity`.
   - **Combined**: Upload both a chart screenshot and OHLCV CSV/JSON for independent comparison.
4. **Live Data & Host Verification Limitation**: Claude's code-execution sandbox has no outbound internet access by default, so live market quotes, news, and macro calendars are not guaranteed without connecting the optional local Python CLI or MCP server. Hosted `Claude.ai` execution has **not** been tested in this environment (packaging, `validate_skill_package()`, `secret_scan.py`, and `python -I` isolated execution were verified locally).
5. **Source vs. Skill Packages**: Use `dist/trademind-ai-skill-0.1.0.zip` (or `dist/trademind-ai-skill.zip`) for Claude Skill upload, and `dist/Trade-Mind-AI-source-0.1.0.zip` for full Python runtime source installation.

---

## Automated Installation Helper

You can install (copy) the skill files (`SKILL.md`, `knowledge/`, `rules/`)
into the appropriate directory using `scripts/install_skill.py`:

```bash
# Project-level install for Google Antigravity / Gemini CLI
python scripts/install_skill.py --platform antigravity --scope project

# Global install for Claude Code
python scripts/install_skill.py --platform claude --scope global

# Project-level install for OpenAI Codex (vendor-neutral .agents/skills)
python scripts/install_skill.py --platform codex --scope project

# Install for all supported platforms at once (project scope)
python scripts/install_skill.py --platform all --scope project

# Package and validate a ZIP archive for Claude.ai skill upload
python scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
python scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip
```

Windows PowerShell example:

```powershell
.\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip
.\.venv\Scripts\python.exe scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip
```

See [CLAUDE_SKILL_PACKAGING.md](CLAUDE_SKILL_PACKAGING.md) for full Claude.ai / Claude Code packaging, runtime MCP/CLI integration, and troubleshooting details.

Use `--dry-run` to preview target paths without copying files.

---

## Manual Installation

Copy `SKILL.md`, `knowledge/`, and `rules/` into your target skill folder:

- **macOS / Linux (Claude Code global example)**:
  ```bash
  mkdir -p ~/.claude/skills/trademind-ai
  cp -R SKILL.md knowledge rules ~/.claude/skills/trademind-ai/
  ```
- **Windows PowerShell (Antigravity global example)**:
  ```powershell
  $dest = "$env:USERPROFILE\.gemini\skills\trademind-ai"
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  Copy-Item -Recurse -Force SKILL.md, knowledge, rules $dest
  ```

---

## Python Runtime Setup (Optional — Required for Layer 2 & Layer 3)

If you want the AI agent to execute Python-based market data, indicator,
signal, or paper-trading workflows locally:

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```
