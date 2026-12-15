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
