# TradeMind AI `v0.1.0` — Release Notes

**Release Date:** 2026-12-16  
**Package Version:** `0.1.0` (`pyproject.toml`, `trademind.__version__`, `SKILL.md`)

## Deliverables
- **Standalone Claude Skill ZIP:** `dist/trademind-ai-skill-0.1.0.zip` (also `dist/trademind-ai-skill.zip`)
- **Complete Source Repository ZIP:** `dist/Trade-Mind-AI-source-0.1.0.zip`

## Highlights
- **Dual-Mode & Combined Analysis:** Preserves chart screenshot Visual Analysis (`[visually_estimated]`), adds stdlib-only CSV/JSON Quantitative Analysis (`[quantitatively_calculated]`) via `scripts/standalone_analyze.py`, and provides Combined Analysis with strict symbol/timeframe verification and conflict/missing-context `NO_TRADE` safety.
- **Five Supported Markets:** Crypto, Forex, Stocks (`equity`), Indices (`index`), and Commodities (`commodity`) with verified-metadata position sizing and session/gap awareness.
- **Safety & Paper Default:** `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false` remain enforced by default; manual approval and pre-execution safety gates remain intact.
- **Security & Packaging:** Automated `scripts/secret_scan.py` reports `0` findings across the repository and both release ZIPs; `.env`, credentials, caches, and local runtime artifacts are excluded.

## Known Unverified Boundaries
- **Hosted `Claude.ai` Execution:** End-to-end upload and execution inside a live `Claude.ai` / Claude Desktop host session have **not** been tested.
- **Original `SOLUSDT` Dataset:** External unmodified `SOLUSDT` export testing has **not** been executed in this environment.
- **Live External Providers & Sandbox Credentials:** Live API/broker sandbox integration tests (`TRADEMIND_RUN_LIVE_TESTS=1`) remain skipped without live test credentials.
