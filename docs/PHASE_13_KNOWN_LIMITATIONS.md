# Phase 13 Known Limitations

1. Key-gated market-data, news, calendar, and broker integrations (`Alpha Vantage`, `Finnhub`, `FMP`, `NewsAPI`, `MarketNewsAPI`, `FRED`, `Trading Economics`, `Alpaca`, `CCXT`) remain mock-tested until user credentials are provided.
2. `PaperTradingMonitorRunner` polls on-demand while the process is running; there is no background OS service/daemon installed by default.
3. `python -m trademind paper` currently defaults to `BinanceAdapter` for public crypto OHLCV; multi-provider selection via CLI flags can be extended in a future phase.
4. Forward paper-trading performance requires 30+ closed trades before statistical metrics (like Sharpe ratio) carry meaningful confidence.
