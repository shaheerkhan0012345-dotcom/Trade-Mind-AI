# TradeMind AI (`v0.1.0`)

**Universal Open-Source AI Trading Intelligence Skill**

> **GitHub Description**: Universal open-source AI Trading Intelligence Skill for Claude, ChatGPT/Codex, Google Antigravity, and Gemini CLI — combining 25 researched trading knowledge modules, multi-market data & news intelligence, technical/SMC analysis, risk-governed signal generation, causal backtesting, and paper trading.
>
> **Topics**: `ai-agents`, `agent-skills`, `trading`, `quantitative-finance`, `market-analysis`, `technical-analysis`, `backtesting`, `paper-trading`, `risk-management`, `mcp`

> [!WARNING]
> TradeMind AI is an open-source research, educational, and simulation framework.
> It is not financial advice. Live trading is **disabled by default**
> (`TRADEMIND_EXECUTION__MODE=paper`, `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`).

---

## Three-Layer Architecture

| Layer | Location | Responsibility |
| :--- | :--- | :--- |
| **Layer 1: Knowledge Skill** | `SKILL.md`, `knowledge/`, `rules/`, `src/trademind/knowledge/` | Universal Agent Skills definition, 25 researched modules, 3 rulebooks |
| **Layer 2: Intelligence Engine** | `src/trademind/intelligence/` | Multi-market data, news, calendar, 16 indicators, Price Action/SMC/MTF, 18-step strategy pipeline, 22-field risk-governed signals |
| **Layer 3: Execution Layer** | `src/trademind/execution/` | Causal backtesting & walk-forward, paper trading, active monitoring, Alpaca/CCXT adapters, authorization-gated live executor |

---

## Documentation Index

- **Getting Started**: [Quickstart](docs/QUICKSTART.md) | [Installation](docs/INSTALLATION.md) | [API Setup](docs/API_SETUP.md) | [Integrations](docs/INTEGRATIONS.md)
- **Architecture & Modules**: [Architecture](docs/ARCHITECTURE.md) | [Trading Knowledge Guide](docs/TRADING_KNOWLEDGE_GUIDE.md) | [Signal Format](docs/SIGNAL_FORMAT.md)
- **Risk & Execution**: [Risk Management](docs/RISK_MANAGEMENT.md) | [Backtesting](docs/BACKTESTING.md) | [Paper Trading](docs/PAPER_TRADING.md)
- **Release & Governance**: [Feature Checklist](docs/FEATURE_CHECKLIST.md) | [Roadmap](DEVELOPMENT_ROADMAP.md) | [Security](SECURITY.md) | [Contributing](CONTRIBUTING.md) | [Changelog](CHANGELOG.md)

---

## Quick Verification

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
ruff check src tests scripts
mypy src
pytest -v
```

## License

[MIT](LICENSE)
