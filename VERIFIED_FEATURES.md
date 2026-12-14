# Verified Features Matrix — TradeMind AI

Classification categories:
1. **Verified by deterministic tests** — Pure local/deterministic logic verified by unit & integration tests.
2. **Verified against a real external provider** — Public endpoint connectivity and response parsing verified against the live external service.
3. **Implemented but mock-tested** — External API/broker integration verified against official docs and `httpx.MockTransport` / mock clients; not tested against live endpoints (credentials `NOT_CONFIGURED`).
4. **Partially implemented** — Core structure exists with documented limitations.
5. **Not implemented** — Planned in roadmap without runtime implementation.

| Component / Feature | Classification | Evidence / Notes |
| :--- | :--- | :--- |
| Universal `SKILL.md` (`agentskills.io`) | **1. Verified by deterministic tests** | `tests/unit/test_skill_structure.py` |
| 25 Knowledge Modules & 3 Rulebooks (`knowledge/`, `rules/`) | **1. Verified by deterministic tests** | `tests/unit/test_knowledge_base.py`, `test_security_and_compatibility.py` |
| `FileSystemKnowledgeRepository` (`src/trademind/knowledge/`) | **1. Verified by deterministic tests** | `tests/unit/test_security_and_compatibility.py` |
| Cross-platform skill installer (`scripts/install_skill.py`) | **1. Verified by deterministic tests** | Tested `tmp_path` install & Claude.ai ZIP packaging |
| Config, Exceptions & Rotating Secret-Redacting Logging (`core/`) | **1. Verified by deterministic tests** | `test_config.py`, `test_exceptions.py`, `test_logging.py`, `test_phase13_6_system.py` |
| 16 Technical Indicators (`SMA`..`PSAR`) | **1. Verified by deterministic tests** | `tests/unit/test_indicators.py` |
| Price Action, Rule-Based SMC, Volume/Order Flow, MTF | **1. Verified by deterministic tests** | `tests/unit/test_technical_analysis.py` |
| Multi-Market Analytics (FX Pips/Lots, Crypto Funding/Peg, Commodities) | **1. Verified by deterministic tests** | `tests/unit/test_market_data_analytics.py` |
| `MarketDataNormalizer`, `SymbolMapper`, `FallbackMarketDataClient` | **1. Verified by deterministic tests** | `test_market_data_infra_phase13_1.py`, `test_phase13_validation.py` |
| `BinanceAdapter` & `CoinGeckoAdapter` (public endpoints) | **2. Verified against a real external provider** | `python -m trademind doctor`, `TRADEMIND_RUN_LIVE_TESTS=1 pytest tests/integration/test_live_providers.py` |
| `OfficialRSSNewsAdapter` (Fed/ECB/BoE/SEC public RSS/Atom) | **2. Verified against a real external provider** | `python -m trademind doctor`, `python -m trademind news --feed fed_monetary` |
| Key-Gated Market Data (`AlphaVantageAdapter`, `FinnhubAdapter`, `FMPAdapter`) | **3. Implemented but mock-tested** | `test_market_data_adapters.py`, `test_market_data_infra_phase13_1.py` |
| Key-Gated News & Calendar (`Finnhub*`, `NewsAPI`, `FMP*`, `MarketNewsAPI`, `TE`, `FRED`) | **3. Implemented but mock-tested** | `test_news_and_calendar.py`, `test_news_calendar_phase13_2.py` |
| `NewsProcessor`, `NewsStore`, `CalendarStore`, `assess_event_impact` | **1. Verified by deterministic tests** | `test_news_and_calendar.py`, `test_news_calendar_phase13_2.py` |
| `CentralIntelligenceEngine` & `StrategyEvaluationEngine` (6 strategies) | **1. Verified by deterministic tests** | `test_strategy_and_pipeline.py`, `test_intelligence_integration_phase13_3.py` |
| `TradeSignalGenerator` & `RiskManagementEngine` | **1. Verified by deterministic tests** | `tests/unit/test_signals_and_risk.py` |
| Causal `BacktestEngine`, 12 Metrics & Walk-Forward | **1. Verified by deterministic tests** | `tests/unit/test_execution_layer.py` |
| `PaperTradingEngine`, `SignalTracker`, `PerformanceAnalyticsEngine` | **1. Verified by deterministic tests** | `test_paper_execution_phase13_4.py`, `test_tracking_analytics_phase13_5.py` |
| `MonitoringScheduler`, `ProviderHealthTracker`, `OperationalReport` | **1. Verified by deterministic tests** | `tests/unit/test_phase13_6_system.py` |
| Broker Adapters (`AlpacaBrokerAdapter`, `CCXTBrokerAdapter`) & `AuthorizedLiveExecutor` | **3. Implemented but mock-tested** | `tests/unit/test_execution_layer.py`, `test_live_sell_and_binance_futures.py` |
| `TradeMindMCPTools` (8 read-only tools) | **1. Verified by deterministic tests** | `tests/unit/test_integrations_and_mcp.py` |
| `FastMCP` server entrypoint (`src/trademind/mcp/server.py`) | **4. Partially implemented** | Requires optional `pip install -e ".[mcp]"`; not runtime-tested with `mcp` installed |
| Optional FastAPI HTTP service (`trademind.api`) | **5. Not implemented** | Planned for a future phase; no runtime code exists |
