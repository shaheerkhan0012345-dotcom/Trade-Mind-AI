# Phase 13 Implementation Plan — Real Market Data & Paper-Trading Validation

## 1. Existing Components to Reuse
- **Layer 1 (`SKILL.md`, `knowledge/`, `rules/`, `FileSystemKnowledgeRepository`)**: Preserved unchanged as the universal knowledge and rule foundation.
- **Layer 2 Data Adapters (`src/trademind/intelligence/market_data/`, `news/`, `calendar/`)**: Reuse `BinanceAdapter`, `CoinGeckoAdapter`, `AlphaVantageAdapter`, `FinnhubAdapter`, `FMPAdapter`, `FinnhubNewsAdapter`, `NewsAPIAdapter`, `FMPNewsAdapter`, `MarketNewsAPIAdapter`, `OfficialRSSNewsAdapter`, `FinnhubCalendarAdapter`, `FMPCalendarAdapter`, `TradingEconomicsCalendarAdapter`, and `FREDAdapter`, plus `TTLCache` and `IntegrationManager`.
- **Layer 2 Intelligence (`indicators/`, `analysis/`, `strategy/`, `signals/`)**: Reuse `IndicatorEngine`, `TechnicalAnalysisEngine`, `CentralIntelligenceEngine`, `RiskManagementEngine`, and `TradeSignalGenerator`.
- **Layer 3 Execution (`paper/`, `monitoring/`, `backtest/`, `live/`)**: Reuse and extend `PaperTradingEngine`, `TradeMonitorService`, and `BacktestEngine`.

## 2. Components Requiring Modification
- **`src/trademind/core/config.py` & `.env.example`**: Add `MonitoringSettings` (polling interval, candle freshness limit, persistent state path, paper execution toggle) and simulated fee/slippage settings while keeping `mode="paper"` and `live_trading_enabled=False`.
- **`src/trademind/execution/paper/engine.py`**: Extend with limit/stop order support, order cancellation, position reduction, partial fills, duplicate signal checks, and JSON state persistence (`save_state` / `load_state`).
- **`pyproject.toml`**: Add `[project.scripts] trademind = "trademind.cli:main"` entrypoint.

## 3. New Components Required
- **`src/trademind/intelligence/market_data/capabilities.py`**: Provider capability matrix (`ProviderCapabilities`).
- **`src/trademind/intelligence/market_data/normalizer.py`**: Unified `MarketDataNormalizer`, `NormalizedCandle`, `DataQualityTier`, and data-quality scoring.
- **`src/trademind/execution/tracking/`**: Persistent `SignalTracker` (`SignalRecord`, MFE/MAE, chronological evaluation) and `PerformanceAnalyticsEngine` (reproducible metrics separated by backtest/paper/live).
- **`src/trademind/execution/monitoring/runner.py`**: `PaperTradingMonitorRunner` with single-cycle and bounded-loop execution, new-candle detection, and graceful state recovery.
- **`src/trademind/cli.py` & `src/trademind/__main__.py`**: `python -m trademind doctor`, `paper`, and `performance` commands.

## 4. External API Dependencies
- **Public (No Key Required)**: Binance public market data (`/api/v3/ping`, `/api/v3/klines`, `/api/v3/ticker/24hr`), CoinGecko `/ping`, Official Fed/ECB/SEC RSS feeds.
- **API-Key Gated**: CoinGecko Demo/Pro, Alpha Vantage, Finnhub, Financial Modeling Prep, NewsAPI, MarketNewsAPI, FRED, Trading Economics, Alpaca.

## 5. Testing Strategy
- **Unit Tests (No Network / No Credentials)**: Deterministic `httpx.MockTransport` and synthetic OHLCV tests for normalization, quality scoring, paper order types, persistence recovery, signal tracking, performance analytics, monitor runner, and `doctor` CLI.
- **Opt-In Live Integration Tests (`tests/integration/test_live_providers.py`)**: Gated behind `TRADEMIND_RUN_LIVE_TESTS=1`; never places real orders.

## 6. Known Limitations
- Key-gated providers cannot be live-verified without user-supplied credentials.
- Monitoring runs only while the CLI/runner process is active (no background daemon implied).
