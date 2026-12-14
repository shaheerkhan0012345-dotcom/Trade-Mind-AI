# TradeMind AI — Multi-Market Support & Readiness Matrix (Phase 14.1)

## 1. Market Categories & Provider Status

| Market | Preferred Providers | Supported Timeframes | Verification Status | Key Market Handling |
|---|---|---|---|---|
| **Cryptocurrency** | `binance`, `coingecko` | `1m`–`1w` (`binance`), `1h`–`1w` (`coingecko`) | **Verified against real external providers** (`binance`, `coingecko`) | 24/7 trading, no weekend gaps; CoinGecko `/ohlc` omits volume (`0.0`). |
| **Forex** | `finnhub`, `fmp`, `alphavantage` | `1h`–`1w` (`finnhub`), `1d` (`fmp`, `alphavantage`) | **Implemented but mock-tested** (`NOT_CONFIGURED` without API key) | 6-letter pair normalization (`EUR/USD`, `OANDA:EUR_USD`), FX sessions, Fri–Sun weekend gaps expected. |
| **Stocks / Equities** | `finnhub`, `fmp`, `alphavantage` | `1m`–`1w` (`finnhub`), `1d` (`fmp`, `alphavantage`) | **Implemented but mock-tested** (`NOT_CONFIGURED` without API key) | Exchange tickers, overnight/weekend/holiday gaps, split/dividend & delayed-feed awareness. |
| **Indices** | `finnhub`, `fmp` | `1m`–`1w` (`finnhub`), `1d` (`fmp`) | **Implemented but mock-tested** (`NOT_CONFIGURED` without API key) | Benchmark indices (`SPX`/`^GSPC`, `NDX`, `DJI`) distinguished from tradable ETFs (`SPY`, `QQQ`). |
| **Commodities** | `fmp`, `alphavantage` | `1d` (`fmp`, `alphavantage`) | **Implemented but mock-tested** (`NOT_CONFIGURED` without API key) | Spot (`WTI`, `BRENT`) vs futures (`GC`, `SI`, `CL`, `NG`) with unit/currency & rollover notes. |

## 2. Strategy Compatibility by Market

| Strategy | Crypto | Forex | Equities | Indices | Commodities | Volume Requirement |
|---|---|---|---|---|---|---|
| `trend_following` | Yes | Yes | Yes | Reference | Yes | No |
| `pullback_trading` | Yes | Yes | Yes | Reference | Yes | No |
| `range_trading` | Yes | Yes | Yes | Reference | Yes | No |
| `mean_reversion` | Yes | Yes | Yes | Reference | Yes | No |
| `momentum_continuation` | Yes (Binance) | No (OTC) | Yes | No | Yes | Requires reliable volume |
| `volatility_breakout` | Yes (Binance) | No (OTC) | Yes | No | Yes | Requires reliable volume |

## 3. Conversational Request Resolution (`analyze` CLI)

```powershell
# Live public crypto analysis
python -m trademind analyze --query "Analyze BTCUSDT on the 1-hour timeframe."

# Offline resolution & readiness inspection for key-gated markets
python -m trademind analyze --query "Analyze EURUSD on the 4-hour timeframe." --offline
python -m trademind analyze --query "Analyze AAPL on the daily timeframe." --offline
python -m trademind analyze --query "Analyze the S&P 500." --offline
python -m trademind analyze --query "Analyze gold." --offline
```

## 4. Safety Defaults
- `TRADEMIND_EXECUTION__MODE=paper`
- `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`
- Unavailable key-gated markets report `provider_configured=false`, `data_retrieved=false`, and explicit credential instructions; data is never fabricated.
