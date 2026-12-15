# Verified Features Matrix — TradeMind AI

Classification categories:
1. **Deterministically tested** — Pure local/deterministic logic verified by unit & integration tests.
2. **Verified against a real external provider / runtime** — Verified against real `mcp` runtime or live public endpoints (when `TRADEMIND_RUN_LIVE_TESTS=1` is enabled).
3. **Mock-tested** — External API/broker integration verified against `httpx.MockTransport` / mock clients; live endpoints require credentials (`TRADEMIND_RUN_LIVE_TESTS=1`).
4. **Partially implemented** — Core structure exists with documented limitations.
5. **Not implemented** — Planned in roadmap without runtime implementation.

| Component / Feature | Classification | Evidence / Notes |
| :--- | :--- | :--- |
| Universal `SKILL.md` (`agentskills.io`) & 25 Knowledge Modules | **1. Deterministically tested** | `test_skill_structure.py`, `test_knowledge_base.py`, `test_claude_packaging_phase15_2.py` |
| Portable Skill Packager (`scripts/install_skill.py`) & `dist/trademind-ai-skill*.zip` | **1. Deterministically tested** | `validate_skill_package` passes (`81,783` bytes) |
| Config, Exceptions, Secret Redaction (`core/security.py`, `logging.py`) | **1. Deterministically tested** | `test_security_phase20_2.py`, `test_config.py`, `test_logging.py` |
| Atomic Persistence, Schema Migration & SHA-256 `BackupManager` (`core/persistence.py`) | **1. Deterministically tested** | `test_persistence_recovery_phase20_3.py` |
| `RetryPolicy`, `RateLimiter`, `ResilientProviderExecutor`, `ProviderCircuitBreaker` | **1. Deterministically tested** | `test_provider_resilience_phase20_4.py` |
| 16 Technical Indicators, Market Structure, Liquidity/S&R, Price Action, MTF Confluence | **1. Deterministically tested** | `test_indicators.py`, `test_market_structure_phase18_1.py`..`test_multi_timeframe_phase18_4.py` |
| `MarketRegimeDetector`, `ADVANCED_STRATEGY_REGISTRY`, `UnifiedIntelligencePipeline` | **1. Deterministically tested** | `test_strategy_regime_phase18_5.py`, `test_unified_intelligence_phase18_6.py` |
| `SkillEngineInterface` (`17` tools) & `TradeMindToolInterface` (`28` tools) | **1. Deterministically tested** | `test_mcp_tool_interface_phase15_3.py`, `test_phase21_4_claude_e2e.py` |
| `MCPServer` / `FastMCP` (`src/trademind/mcp/server.py`) | **2. Verified against real MCP runtime** | `tests/integration/test_mcp_runtime_live.py` (`mcp 2.x` installed & exercised) |
| `BinanceAdapter`, `CoinGeckoAdapter`, `OfficialRSSNewsAdapter` | **3. Mock-tested (live opt-in)** | Mock-tested in unit suites; `tests/integration/test_live_providers.py` skipped without `TRADEMIND_RUN_LIVE_TESTS=1` |
| Key-Gated Data/News/Calendar (`AV`, `Finnhub`, `FMP`, `NewsAPI`, `MarketNewsAPI`, `TE`, `FRED`) | **3. Mock-tested** | Mock-tested; requires user API keys |
| Approval Workflow (`ApprovalWorkflowStore`), `ExecutionGate`, `PaperTradingEngine` | **1. Deterministically tested** | `test_signal_lifecycle_phase16_1.py`..`test_phase16_6_approval_e2e.py` |
| Sandbox Brokers (`AlpacaBrokerAdapter`, `BinanceSpotTestnetAdapter`, `CCXTBrokerAdapter`) | **3. Mock-tested (live opt-in)** | `test_sandbox_architecture_phase17_1.py`..`test_phase17_6_sandbox_e2e.py` (`test_phase17_6_sandbox_e2e.py` skipped without live sandbox creds) |
| Historical Backtesting, Execution Sim, Analytics, Walk-Forward, Optimization, Qualification | **1. Deterministically tested** | `test_historical_backtest_phase19_1.py`..`test_unified_research_phase19_6.py` |
| Claude.ai Browser/Desktop UI Upload | **4. Partially implemented** | ZIP validated locally; live Claude.ai UI upload requires manual verification in user's Claude account |
| Optional FastAPI HTTP Service (`trademind.api`) | **5. Not implemented** | Planned outside current CLI/MCP scope |
