# Verified Features Matrix — TradeMind AI

Classification categories:
1. **Verified working** — Pure local/deterministic logic verified by unit & integration tests.
2. **Implemented but mock-tested** — External API/broker integration verified against official docs and `httpx.MockTransport` / mock clients; not tested against live endpoints.
3. **Partially implemented** — Core structure exists with documented limitations.
4. **Documentation only** — Documented in roadmap/guides without code.
5. **Broken or missing** — Not present or non-functional.

| Component / Feature | Classification | Evidence / Notes |
| :--- | :--- | :--- |
| Universal `SKILL.md` (`agentskills.io`) | **1. Verified working** | `tests/unit/test_skill_structure.py` |
| 25 Knowledge Modules & 3 Rulebooks (`knowledge/`, `rules/`) | **1. Verified working** | `tests/unit/test_knowledge_base.py`, `test_security_and_compatibility.py` |
| `FileSystemKnowledgeRepository` (`src/trademind/knowledge/`) | **1. Verified working** | `tests/unit/test_security_and_compatibility.py` |
| Cross-platform skill installer (`scripts/install_skill.py`) | **1. Verified working** | Tested `tmp_path` install & Claude.ai ZIP packaging |
| Config, Exceptions & Secret-Redacting Logging (`core/`) | **1. Verified working** | `test_config.py`, `test_exceptions.py`, `test_logging.py` |
| 16 Technical Indicators (`SMA`..`PSAR`) | **1. Verified working** | `tests/unit/test_indicators.py` |
| Price Action, Rule-Based SMC, Volume/Order Flow, MTF | **1. Verified working** | `tests/unit/test_technical_analysis.py` |
| Multi-Market Analytics (FX Pips/Lots, Crypto Funding/Peg, Commodities) | **1. Verified working** | `tests/unit/test_market_data_analytics.py` |
| `TTLCache` & Freshness Classification | **1. Verified working** | `tests/unit/test_integrations_and_mcp.py` |
| 14-Step `NewsProcessor` & Prompt-Injection Sanitizer | **1. Verified working** | `test_news_and_calendar.py`, `test_security_and_compatibility.py` |
| 18-Step `CentralIntelligenceEngine` & `StrategyEvaluationEngine` | **1. Verified working** | `tests/unit/test_strategy_and_pipeline.py` (look-ahead fix applied) |
| 22-Field `TradeSignalGenerator` & `RiskManagementEngine` | **1. Verified working** | `tests/unit/test_signals_and_risk.py` |
| Causal `BacktestEngine`, 12 Metrics & Walk-Forward | **1. Verified working** | `tests/unit/test_execution_layer.py` (mark-to-market equity fix applied) |
| `PaperTradingEngine` & `TradeMonitorService` | **1. Verified working** | `tests/unit/test_execution_layer.py` (short collateral check applied) |
| Market Data Adapters (Binance, CoinGecko, Alpha Vantage, Finnhub, FMP) | **2. Implemented but mock-tested** | `tests/unit/test_market_data_adapters.py` |
| News & Calendar Adapters (Finnhub, NewsAPI, FMP, MarketNewsAPI, RSS, TE, FRED) | **2. Implemented but mock-tested** | `test_news_and_calendar.py`, `test_integrations_and_mcp.py` |
| Broker Adapters (`AlpacaBrokerAdapter`, `CCXTBrokerAdapter`) & `AuthorizedLiveExecutor` | **2. Implemented but mock-tested** | `tests/unit/test_execution_layer.py` |
| `TradeMindMCPTools` (8 read-only tools) | **1. Verified working** | `tests/unit/test_integrations_and_mcp.py` |
| `FastMCP` server entrypoint (`src/trademind/mcp/server.py`) | **3. Partially implemented** | Requires optional `pip install -e ".[mcp]"`; not runtime-tested with `mcp` installed |
| Binance Futures (`fetch_futures_metrics`) | **2. Implemented but mock-tested** | Routed through `BaseMarketDataAdapter._request_json` (`test_live_sell_and_binance_futures.py`) |
| Optional FastAPI HTTP service (`trademind.api`) | **5. Broken or missing** | Planned for Phase 5; not yet implemented |
