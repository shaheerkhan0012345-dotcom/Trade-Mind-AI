# TradeMind AI — Python Runtime & Tool Interface Guide (Phase 21.3)

## 1. Installation (Windows PowerShell, Python 3.11+)

```powershell
# 1. Create and activate a clean virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install the core runtime (without dev-only packages)
pip install -e .

# Optional: install MCP server support if connecting via FastMCP
pip install -e ".[mcp]"

# 3. Create .env from template (keep live trading disabled)
Copy-Item .env.example .env
```

Verify installation, initialize storage, and check runtime health:

```powershell
.\.venv\Scripts\python.exe -c "from trademind.core.runtime import initialize_runtime_storage, check_runtime_health; initialize_runtime_storage('data'); print(check_runtime_health(state_dir='data').model_dump_json(indent=2))"
```

---

## 2. Runtime Startup & CLI Commands

```powershell
# Check CLI entry point
.\.venv\Scripts\python.exe -m trademind --help

# Verify configured providers
.\.venv\Scripts\python.exe -m trademind doctor

# Route a conversational skill query through Python
.\.venv\Scripts\python.exe -m trademind skill --query "Analyze BTCUSDT on 1h"

# Start optional FastMCP server (requires .[mcp])
.\.venv\Scripts\python.exe -m trademind.mcp.server
```

---

## 3. Tool Interface (`TradeMindToolInterface` & `SkillEngineInterface`)

- `TradeMindToolInterface.EXPOSED_TOOLS`:
  - **Market Data**: `get_market_price`, `get_historical_candles`, `get_market_status`
  - **News & Calendar**: `get_market_news`, `get_economic_events`, `analyze_news_context`
  - **Analysis & Risk**: `analyze_market`, `calculate_indicators`, `analyze_market_structure`, `evaluate_strategies`, `calculate_risk`
  - **Signals & Approvals**: `generate_signal`, `explain_signal`, `get_signal_history`, `list_pending_signals`, `get_signal_details`, `approve_signal`, `reject_signal`, `cancel_signal`, `get_approval_history`
  - **Paper Execution & Backtests**: `get_paper_account`, `get_open_positions`, `get_order_history`, `get_performance_report`, `submit_approved_paper_order` (routed strictly through `ExecutionGate`), `get_backtest_results`, `get_runtime_health`
- `SkillEngineInterface.ALLOWED_TOOLS` additionally exposes `run_unified_analysis`, `compare_instruments`, `run_strategy_research`, and `compare_backtest_strategies`.

---

## 4. Environment Variable Reference (`.env.example`)

- `TRADEMIND_EXECUTION__MODE=paper` (default; keep `paper`)
- `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` (default; keep `false`)
- `TRADEMIND_MARKET_DATA__PROVIDER` (`binance`, `coingecko`, `finnhub`, `fmp`, `alphavantage`, or `none`)
- `TRADEMIND_NEWS__PROVIDER` (`rss`, `finnhub`, `newsapi`, `fmp`, `marketnews`, or `none`)
- `TRADEMIND_CALENDAR__PROVIDER` (`fred`, `tradingeconomics`, or `none`)
- `TRADEMIND_SKILL_ROOT` (optional override when running from an installed wheel outside a repo checkout)

---

## 5. Troubleshooting

- **Runtime healthy (`runtime_ready: true`) but `providers_configured: []`**: Configure provider keys in `.env` or use public Binance/CoinGecko/RSS adapters, then run `python -m trademind doctor`.
- **`mcp` import error on `trademind.mcp.server`**: Install the optional extra with `pip install -e ".[mcp]"`.
- **`ExecutionGate` rejects `submit_approved_paper_order`**: Ensure the proposal exists, is `APPROVED`, has not expired, and has not been modified since approval.
