# TradeMind AI Python Engine & MCP Tool Interface

This document describes the structured AI assistant tool interface implemented in `src/trademind/mcp/interface.py` (`TradeMindToolInterface`) and exposed over the FastMCP server in `src/trademind/mcp/server.py`.

---

## 1. Exposed Tools (19 Operations)

All exposed tools are **read-only or paper-state-only**. No live broker order submission tool is exposed.

### Market Data
| Tool | Inputs | Description |
|---|---|---|
| `resolve_instrument` | `query: str`, `market: str \| None = None`, `provider: str \| None = None` | Resolve natural-language query or ticker into canonical symbol, market, and optional provider symbol. |
| `get_market_data` | `symbol: str`, `market: str = "crypto"` | Fetch latest quote and freshness metadata. |
| `get_historical_candles` | `symbol: str`, `market: str = "crypto"`, `timeframe: str = "1h"`, `limit: int = 100`, `start_date: str \| None = None`, `end_date: str \| None = None` | Fetch and normalize OHLCV candles with UTC date filtering and data-quality validation. |
| `get_market_status` | `symbol: str \| None = None`, `market: str = "crypto"` | Check market session status and configured market provider health. |

### News & Economic Calendar
| Tool | Inputs | Description |
|---|---|---|
| `get_market_news` | `symbols: list[str] \| None = None`, `market: str \| None = None`, `limit: int = 10` | Retrieve financial news items with publisher attribution. |
| `get_economic_events` | `days_ahead: int = 7`, `start_date: str \| None = None`, `end_date: str \| None = None` | Retrieve economic calendar events with optional UTC date window filtering. |
| `analyze_news_context` | `symbol: str`, `market: str = "crypto"`, `limit: int = 10` | Run `NewsProcessor` + `NewsBriefingGenerator` for credibility, sentiment, and catalyst context. |

### Technical, Structure, Strategy & Risk Analysis
| Tool | Inputs | Description |
|---|---|---|
| `analyze_market` | `symbol: str`, `market: str = "crypto"`, `timeframe: str = "1h"`, `limit: int = 100` | Run causal `TechnicalAnalysisEngine` report. |
| `calculate_indicators` | `symbol: str`, `market: str = "crypto"`, `timeframe: str = "1h"`, `limit: int = 100` | Compute the 16-indicator technical suite. |
| `analyze_market_structure` | `symbol: str`, `market: str = "crypto"`, `timeframe: str = "1h"`, `limit: int = 100` | Extract trend, Price Action, SMC (BOS/CHoCH/FVG/Order Blocks), and S/R levels. |
| `evaluate_strategies` | `symbol: str`, `market: str = "crypto"`, `timeframe: str = "1h"`, `limit: int = 100`, `account_equity: float = 100000.0`, `max_risk_pct: float = 1.0` | Evaluate registered strategies against regime and indicators. |
| `calculate_risk` | `symbol: str`, `direction: str`, `entry_price: float`, `stop_loss: float`, `market: str = "crypto"`, `account_equity: float = 100000.0`, `max_risk_pct: float = 1.0` | Deterministic `RiskManagementEngine` position sizing and exposure check. |

### Signals
| Tool | Inputs | Description |
|---|---|---|
| `generate_signal` | `symbol: str`, `market: str = "crypto"`, `timeframe: str = "1h"`, `limit: int = 100`, `account_equity: float = 100000.0`, `max_risk_pct: float = 1.0` | Generate a risk-governed `LONG`/`SHORT`/`NO_TRADE` signal without executing orders. |
| `explain_signal` | `signal_id: str \| None = None` | Explain a tracked signal (or latest signal) including rejection reasons. |
| `get_signal_history` | `symbol: str \| None = None`, `limit: int = 20` | Retrieve tracked signal history from `signal_tracker.json`. |

### Paper Trading (Simulated Read-Only)
| Tool | Inputs | Description |
|---|---|---|
| `get_paper_account` | *(none)* | Read-only simulated paper balance, equity, PnL, and drawdown. |
| `get_open_positions` | `symbol: str \| None = None` | List open simulated paper positions. |
| `get_order_history` | `symbol: str \| None = None`, `limit: int = 50` | List simulated paper order history. |
| `get_performance_report` | *(none)* | Compute forward paper-trading performance analytics. |

---

## 2. Standard Output Schema (`ToolResponse`)

Every tool returns a JSON-serializable object with this envelope:

```json
{
  "success": true,
  "market": "crypto",
  "instrument": "BTCUSDT",
  "timeframe": "1h",
  "data_timestamp": "2026-12-14T12:00:00+00:00",
  "data_status": "validated",
  "result": {},
  "warnings": [],
  "errors": []
}
```

On failure, `success` is `false`, `data_status` is `"error"`, `result` is `{}`, and `errors` contains `[{"type": "...", "message": "...", "context": {...}}]`.

---

## 3. Installation & Startup

Install TradeMind AI with the optional MCP dependency:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[mcp]"
```

Configure `.env` (keep paper-only defaults):

```env
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false
TRADEMIND_MARKET_DATA__PROVIDER=binance
TRADEMIND_NEWS__PROVIDER=official_rss
```

Start the MCP server (stdio transport via `FastMCP`):

```powershell
.\.venv\Scripts\python.exe -m trademind.mcp.server
```

`run_mcp_server()` catches `KeyboardInterrupt` and closes underlying provider HTTP clients in a `finally:` block.

---

## 4. Reliability, Validation & Security Boundaries

- **Input validation**: Market categories (`AssetClass`), timeframes (`Timeframe`), symbols (`validate_tool_symbol`), ISO-8601 date ranges (`start_date < end_date`), numeric bounds (`limit`, `days_ahead`, `account_equity`, `max_risk_pct`), and shell/script injection patterns are validated before execution.
- **Timeouts & retries**: Provider calls run with a configurable timeout (default `15.0s`) and controlled retry (default `1` retry on `ProviderUnavailableError` / `RateLimitError` / timeouts; validation errors are never retried).
- **Output cap**: Oversized list fields (`candles`, `items`, `events`, `records`, `orders`, `positions`) are truncated when serialized `result` exceeds `max_output_bytes` (default `128000`) with an explicit warning.
- **Security**: No arbitrary Python or shell execution, no raw environment variables or API secrets in tool outputs, and no execution-approval or risk-management bypasses.

---

## 5. Troubleshooting

- **`ConfigurationError: Optional 'mcp' package is not installed`**: Run `pip install -e ".[mcp]"` in `.venv`.
- **`No OHLCV-capable market data adapter configured`**: Set `TRADEMIND_MARKET_DATA__PROVIDER` (for example `binance`) in `.env`.
- **`data_status: "stale"`**: Upstream candle timestamps exceeded freshness thresholds; verify provider connectivity and exchange status before relying on the analysis.
