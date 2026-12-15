# TradeMind AI — Complete User & Installation Guide (Phase 21.5)

---

## 1. Prerequisites & Installation (Windows PowerShell)

1. **Install Python 3.11 or newer** from [python.org](https://www.python.org/downloads/) (check **"Add python.exe to PATH"**).
2. **Download or clone the TradeMind AI repository**, then open **Windows PowerShell** in the project folder:

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install the TradeMind AI Python runtime
pip install -e .

# Optional: install MCP server support (needed if connecting Claude via stdio MCP)
pip install -e ".[mcp]"

# 3. Run the guided first-time setup (creates .env from .env.example, initializes data/)
.\.venv\Scripts\python.exe scripts/setup_trademind.py
```

3. **Install the AI Skill Package (Separate from Python Runtime)**:
   - **Claude.ai**: Build or locate `dist/trademind-ai-skill.zip` (`.\.venv\Scripts\python.exe scripts/install_skill.py --package-zip dist/trademind-ai-skill.zip`), then upload it in **Claude.ai -> Customize -> Skills -> Create skill / Upload skill**.
   - **Claude Code**: Run `.\.venv\Scripts\python.exe scripts/install_skill.py --platform claude --scope project`.
4. **Initial Health Check**:

```powershell
.\.venv\Scripts\python.exe -m trademind doctor
```

---

## 2. Safe Configuration Examples (`.env` Placeholders Only)

Copy `.env.example` to `.env` and fill **only** the providers you intend to use. Never commit `.env`.

```env
# Mandatory Safety Defaults (keep these unchanged)
TRADEMIND_EXECUTION__MODE=paper
TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false

# Public Crypto Data (Binance public endpoints; no key needed for market candles)
TRADEMIND_MARKET_DATA__PROVIDER=binance

# CoinGecko (optional public/demo key)
# TRADEMIND_MARKET_DATA__PROVIDER=coingecko
# TRADEMIND_MARKET_DATA__API_KEY=your_coingecko_key_here

# News (official RSS works without API keys; Finnhub/NewsAPI/FMP require keys)
TRADEMIND_NEWS__PROVIDER=rss
# TRADEMIND_NEWS__API_KEY=your_news_api_key_here

# Economic Calendar (optional: fred or tradingeconomics)
# TRADEMIND_CALENDAR__PROVIDER=fred
# TRADEMIND_CALENDAR__API_KEY=your_fred_api_key_here

# Alpaca Paper Trading Sandbox (optional)
TRADEMIND_EXECUTION__SANDBOX_ENABLED=false
TRADEMIND_EXECUTION__SANDBOX_BROKER=alpaca_paper
TRADEMIND_EXECUTION__SANDBOX_API_KEY=your_alpaca_paper_key_here
TRADEMIND_EXECUTION__SANDBOX_API_SECRET=your_alpaca_paper_secret_here
TRADEMIND_EXECUTION__SANDBOX_BASE_URL=https://paper-api.alpaca.markets
```

---

## 3. CLI Command Reference (Verified Commands)

| Command | Purpose | Example |
| :--- | :--- | :--- |
| `doctor` | Check configured providers & connectivity | `.\.venv\Scripts\python.exe -m trademind doctor` |
| `analyze` | Analyze a symbol/market/timeframe | `.\.venv\Scripts\python.exe -m trademind analyze --symbol BTCUSDT --market crypto --timeframe 1h` |
| `skill` | Route a natural-language query through Python | `.\.venv\Scripts\python.exe -m trademind skill --query "Analyze BTCUSDT on 1h"` |
| `paper` | Run paper-trading monitor cycle(s) | `.\.venv\Scripts\python.exe -m trademind paper --symbol BTCUSDT --market crypto --timeframe 1h --cycles 1` |
| `performance` | Inspect persisted paper-trading performance | `.\.venv\Scripts\python.exe -m trademind performance` |
| `news` | Fetch and normalize official RSS financial news | `.\.venv\Scripts\python.exe -m trademind news` |
| `monitor-start` | Start foreground monitoring scheduler | `.\.venv\Scripts\python.exe -m trademind monitor-start` |
| `monitor-stop` | Signal running scheduler to stop gracefully | `.\.venv\Scripts\python.exe -m trademind monitor-stop` |
| `monitor-status` | Inspect persisted scheduler & provider health | `.\.venv\Scripts\python.exe -m trademind monitor-status` |
| `report` | Inspect or export latest operational report | `.\.venv\Scripts\python.exe -m trademind report` |

Common errors: `NOT_CONFIGURED` means an API key for that optional provider is unset in `.env`; `AnalysisError` on timeframe means the asset class does not support that timeframe (e.g., `forex` does not support `1m`).

---

## 4. Conversational Usage Guide

- **Analyze Crypto / Forex / Stocks / Indices / Commodities**:
  - *"Analyze BTCUSDT on 1h"*, *"Analyze EURUSD on 4h"*, *"Analyze AAPL on 1d"*, *"Analyze SPX on 1d"*, *"Analyze XAUUSD on 1d"*.
  - Requires a configured market-data provider (Binance/CoinGecko for crypto; Finnhub/FMP/Alpha Vantage for forex/stocks/indices/commodities).
- **Compare Instruments & Inspect Structure / Liquidity**:
  - *"Compare BTCUSDT and ETHUSDT"*, *"Explain market structure and liquidity for BTCUSDT on 1h"*.
- **Signals, Proposals & Manual Approval**:
  - *"Generate a signal for BTCUSDT 1h"*, *"Explain why the signal is NO_TRADE"*, *"Show pending proposals"*, *"Approve SIG-123 for paper execution"*, *"Reject SIG-123"*.
  - Proposals always require explicit user approval referencing the exact signal ID.
- **Paper Orders, Backtesting & Performance**:
  - *"Check paper positions and order history"*, *"Backtest trend_following on BTCUSDT 1h"*, *"Show my performance report"*.

---

## 4.5 Standalone Dual-Mode & Combined Examples (No MCP / No Local Python Required)

1. **Uploading a BTC Chart Screenshot (Visual Mode)**:
   - Upload a BTCUSDT chart image and ask: *"Analyze this BTCUSDT chart screenshot and propose a setup if valid."*
   - TradeMind identifies visible structure, S/R, and plotted indicators, tags estimates as `[visually_estimated]`, and discloses unreadable labels.
2. **Uploading BTC OHLCV CSV Data (Quantitative Mode)**:
   - Upload `examples/sample_btcusdt_1h.csv` and ask: *"Analyze this BTCUSDT 1h CSV with \$10,000 equity and 1% risk."*
   - Claude executes: `python scripts/standalone_analyze.py sample_btcusdt_1h.csv --symbol BTCUSDT --market crypto --timeframe 1h --equity 10000 --risk-pct 1.0`.
3. **Uploading EURUSD OHLCV Data (Forex)**:
   - Upload `examples/sample_eurusd_1h.csv` and ask: *"Analyze EURUSD 1h; pip value per lot is \$10."*
   - Claude executes: `python scripts/standalone_analyze.py sample_eurusd_1h.csv --symbol EURUSD --market forex --timeframe 1h --equity 10000 --pip-value 10`.
   - Without `--pip-value`, TradeMind still reports `stop_distance_pips` and sets `position_size_units = null` rather than inventing lot sizes.
4. **Uploading Stock OHLCV Data (Equities)**:
   - Upload `AAPL_1d.csv` and ask: *"Analyze AAPL daily stock data with \$10,000 equity."*
   - Claude executes: `python scripts/standalone_analyze.py AAPL_1d.csv --symbol AAPL --market equity --timeframe 1d --equity 10000` (session gaps expected; shares sized when equity provided).
5. **Uploading Both a Chart Screenshot and Historical CSV/JSON (Combined Mode)**:
   - Upload both files and ask: *"Compare this chart screenshot with the OHLCV CSV and give me a unified report."*
   - TradeMind runs both analyses independently, compares all 9 dimensions, and outputs the 15-section unified report—defaulting to `NO_TRADE` if they conflict.
6. **Handling `NO_TRADE` Results**:
   - When `< 30` bars, corrupt OHLC values, `R:R < 1.5`, conflicting strategies, or screenshot-vs-CSV conflicts occur, TradeMind returns `NO_TRADE` with explicit reasons and never fabricates entry/stop/target levels.

See [SUPPORTED_MARKETS.md](SUPPORTED_MARKETS.md) and [LIMITATIONS.md](LIMITATIONS.md) for full details.

---

## 5. Troubleshooting

- **Skill not recognized in Claude**: Ensure `trademind-ai/SKILL.md` is inside the ZIP wrapper (`scripts/install_skill.py --validate-zip dist/trademind-ai-skill.zip`) and toggled on under **Customize -> Skills**.
- **Runtime unavailable / MCP connection failure**: Install `pip install -e ".[mcp]"` and start `.\.venv\Scripts\python.exe -m trademind.mcp.server`.
- **Missing API keys / Invalid credentials**: Check `.env`; run `python -m trademind doctor` (`AUTH_FAILED` vs `NOT_CONFIGURED`).
- **No market data / Unsupported symbol or timeframe**: Verify market coverage (`crypto`: `1m`–`1w`; `forex`/`equity`/`index`: `1h`–`1w`; `commodity`: `1d`, `1w`).
- **Provider rate limits**: Built-in `RateLimiter` and `RetryPolicy` back off automatically; reduce polling frequency if repeated `429` errors occur.
- **No trading signal / `NO_TRADE` result**: Expected behavior when data is stale, timeframes conflict, volatility is unstable, or R:R fails policy minimums.
- **Sandbox order rejection**: Verify `ExecutionGate` prerequisites (proposal must be `APPROVED`, unexpired, unmodified, and within risk/balance limits).
- **Storage errors**: Run `scripts/setup_trademind.py` to verify `data/` permissions, or restore from checksummed backups via [RECOVERY_AND_BACKUPS.md](RECOVERY_AND_BACKUPS.md).

---

## 6. Safety & Risk Disclosures

- **Paper & Sandbox Mode**: `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` are enforced by default.
- **Explicit Approval**: No proposal executes without explicit user approval matching the exact proposal hash.
- **No Guarantees**: Backtests, Monte Carlo simulations, and confidence scores are historical/analytical estimates—not guarantees of future returns. Market data from free/OHLCV providers has latency and volume limitations.
