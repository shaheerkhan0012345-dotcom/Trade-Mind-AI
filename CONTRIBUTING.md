# Contributing to TradeMind AI

Thank you for contributing to TradeMind AI!

## Development Setup

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux:        source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

## Quality Gates

Before opening a pull request, verify:

```bash
ruff check src tests scripts
mypy src
pytest -v
```

## Contribution Guidelines

1. **Respect Layer Boundaries**: Keep Layer 1 (`knowledge/`, `rules/`), Layer 2 (`src/trademind/intelligence/`), and Layer 3 (`src/trademind/execution/`) cleanly decoupled via `src/trademind/core/interfaces.py`.
2. **No Fake Data or Silent Fallbacks**: Never fabricate prices, news, or backtest metrics. Always tag delayed/cached data honestly.
3. **Safety First**: Never enable live trading by default or bypass `AuthorizedLiveExecutor` safety checks.
4. **Tests Required**: Include deterministic unit or mock-transport tests for every new adapter, indicator, or execution rule.
