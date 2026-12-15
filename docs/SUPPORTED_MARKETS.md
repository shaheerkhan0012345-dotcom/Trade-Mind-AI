# TradeMind AI — Supported Markets Guide

TradeMind AI supports **five market categories** across both the standalone Claude Skill (`scripts/standalone_analyze.py` + `SKILL.md`) and the full Python runtime (`src/trademind/`).

| Market | Canonical Key (Aliases) | Session Schedule | Volume Handling | Position Sizing Rules |
| :--- | :--- | :--- | :--- | :--- |
| **Cryptocurrency** | `crypto` (`cryptocurrency`) | 24/7 continuous | Exchange volume supported; `0.0` disables volume-gated strategies | Base units (`risk_amount / stop_distance`) when `--equity` & `--risk-pct` provided |
| **Forex** | `forex` (`fx`) | Sun 22:00 UTC – Fri 22:00 UTC | Tick volume unreliable; volume-gated strategies disabled | Reports `stop_distance_pips`; computes lots **only** when `--pip-value` (`pip_value_per_lot`) is supplied |
| **Stocks / Equities** | `equity` (`stock`, `stocks`, `equities`) | Exchange hours (e.g., NYSE/NASDAQ) | Exchange volume supported | Shares (`risk_amount / stop_distance`) when `--equity` & `--risk-pct` provided |
| **Indices** | `index` (`indices`) | Cash index or futures/CFD hours | Unreliable for cash indices | Computes contracts **only** when `--contract-multiplier` is supplied |
| **Commodities** | `commodity` (`commodities`) | ~23h/5d with daily maintenance & weekend closure | Supported for futures/spot when provided | Computes contracts **only** when `--contract-multiplier` is supplied |

## Key Market Distinctions
- **Symbol Ambiguity**: `--market auto` accepts unambiguous symbols like `BTCUSDT` (`crypto`) and `EURUSD` (`forex`), but refuses to guess ambiguous symbols like `XAUUSD` or `SPX500`—specify `--market` explicitly.
- **Session-Aware Gaps**: Weekend and overnight closures in Forex, Stocks, Indices, and Commodities are classified as `expected_session_gaps` rather than corrupt data.
- **No Invented Specs**: TradeMind AI never invents pip values, contract multipliers, tick sizes, or leverage.
