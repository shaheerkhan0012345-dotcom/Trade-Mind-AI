# Verification Matrix — TradeMind AI

| Feature | Implementation | Test type | Verification status | Remaining work |
| :--- | :--- | :--- | :--- | :--- |
| Universal `SKILL.md` & 25 Knowledge Modules | Complete | Unit tests | **Verified locally** | None |
| 3 Rulebooks & `FileSystemKnowledgeRepository` | Complete | Unit + Integration | **Verified locally** | None |
| Cross-Platform Skill Installer (`scripts/install_skill.py`) | Complete | Unit + Dry-run | **Verified locally** | Manual test in external IDE clients |
| Config (`Settings`), Exceptions & Secret Redaction | Complete | Unit tests | **Verified locally** | None |
| 16 Technical Indicators (`SMA`..`PSAR`) | Complete | Unit tests | **Verified locally** | None |
| Price Action, Rule-Based SMC, Volume/Order Flow, MTF | Complete | Unit tests | **Verified locally** | None |
| 14-Step News Processor & Prompt-Injection Sanitizer | Complete | Unit tests | **Verified locally** | None |
| 18-Step `CentralIntelligenceEngine` & `StrategyEvaluationEngine` | Complete | Unit + Integration | **Verified locally** | Historical benchmark calibration |
| 22-Field `TradeSignalGenerator` & `RiskManagementEngine` | Complete | Unit + Integration | **Verified locally** | None |
| Causal `BacktestEngine`, 12 Metrics & Walk-Forward | Complete | Unit + Integration | **Verified locally** | None |
| Simulated `PaperTradingEngine` & `TradeMonitorService` | Complete | Unit + Integration | **Verified locally** | None |
| Market Data Adapters (Binance Spot/Futures, CoinGecko, AV, Finnhub, FMP) | Complete | `httpx.MockTransport` | **Mock-tested** | Live API verification with real keys |
| News & Calendar Adapters (Finnhub, NewsAPI, FMP, MarketNewsAPI, RSS, TE, FRED) | Complete | `httpx.MockTransport` | **Mock-tested** | Live API verification with real keys |
| Broker Adapters (`AlpacaBrokerAdapter`, `CCXTBrokerAdapter`) | Complete | Mock HTTP / Client | **Mock-tested** | Sandbox/paper live API verification |
| `AuthorizedLiveExecutor` (SELL/short, caps, kill switch, audit) | Complete | Mock broker tests | **Verified locally** | Controlled sandbox integration test |
| `TradeMindMCPTools` (8 read-only tools) | Complete | Unit tests | **Verified locally** | None |
| `FastMCP` Server (`src/trademind/mcp/server.py`) | Optional extra | Import/lint/type-check | **Partially verified** | Runtime test with `.[mcp]` installed |
| Optional FastAPI HTTP Service (`trademind.api`) | Planned Phase 5 | None | **Not implemented** | Implement if REST service is needed |
