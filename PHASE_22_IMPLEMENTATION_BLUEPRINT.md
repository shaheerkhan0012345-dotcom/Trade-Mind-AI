# TradeMind AI — Phase 22 Implementation Blueprint (Phases 23–28)

**Scope**: Minimal standalone quantitative CSV/JSON analysis architecture that preserves existing Layer 1–3 code and screenshot analysis without requiring MCP, external servers, user-installed Python, or API keys.

---

## 1. Proposed Standalone Architecture

### Design Principles
1. **Zero External Dependencies**: Standalone scripts use Python 3.11+ standard library only (`argparse`, `csv`, `dataclasses`, `datetime`, `json`, `math`, `pathlib`, `statistics`, `typing`).
2. **Preserve Existing Engine**: `src/trademind/` remains untouched as the full Layer 2/3 runtime for local CLI/MCP/paper/sandbox users.
3. **Preserve Screenshot Workflow**: Existing chart-screenshot analysis (Mode A) remains fully intact.
4. **Three Consistent Modes**:
   - **Mode A (Screenshot)**: Multimodal visual chart analysis via `SKILL.md` + `knowledge/` + `rules/`.
   - **Mode B (Quantitative CSV/JSON)**: User uploads OHLCV `.csv` or `.json` → Claude runs `python scripts/standalone_analyze.py <file> ... --json` → deterministic indicators, structure, strategy evaluation, `LONG`/`SHORT`/`NO_TRADE`, risk sizing, and human-readable report.
   - **Mode C (Combined)**: Runs Mode B on uploaded OHLCV data and cross-checks against Mode A visual chart context, explicitly separating calculated metrics from visual observations.

### Standalone Data Flow
```text
User uploads OHLCV CSV/JSON (+ optional symbol, market, timeframe, account_equity, risk_pct)
  → 1. CSV/JSON Parser & Column Alias Normalizer (time/timestamp/date, open/high/low/close, volume)
  → 2. Market Profile & Data Quality Validator (chronological sort, dedupe, gap detection, closed-bar filter)
  → 3. Indicator Engine (SMA, EMA, RSI, MACD, Stochastic, ATR, ADX, Bollinger Bands)
  → 4. Structure & S/R Engine (swings, HH/HL/LH/LL, BOS/CHoCH, key S/R zones)
  → 5. Strategy & Regime Evaluator (trend, pullback, range, breakout, momentum, mean reversion)
  → 6. Signal & Risk Gate (LONG / SHORT / NO_TRADE, R:R >= 1.5, 1% risk sizing if equity provided)
  → 7. Structured JSON Output → Claude renders human-readable TradeMind report
```

---

## 2. File Ownership: Modify vs. Keep Untouched

### Files That Must Remain Untouched
- All `src/trademind/**` modules (Layer 2 intelligence, Layer 3 execution/paper/brokers/backtesting, CLI, MCP).
- All `knowledge/*.md` (25 trading knowledge modules) and `rules/*.md`.
- `.env.example`, `pyproject.toml`, `scripts/secret_scan.py`.
- All existing passing unit and integration tests (except updating packaging assertions if `scripts/` entries are added to the ZIP in Phase 27).

### Files That Will Be Created or Modified (Phases 23–28)
- **New**:
  - `scripts/standalone_analyze.py` (or modular stdlib package under `scripts/standalone/` bundled cleanly)
  - `docs/STANDALONE_ANALYSIS_GUIDE.md` (bundled as `references/STANDALONE_ANALYSIS_GUIDE.md`)
  - Phase-specific unit & integration tests (`tests/unit/test_standalone_*`, `tests/integration/test_standalone_e2e_phase28.py`)
- **Modified**:
  - `SKILL.md` (add Mode A / B / C decision tree and `python scripts/standalone_analyze.py` invocation instructions without altering Mode A screenshot rules)
  - `docs/SKILL_ARCHITECTURE_AND_INVOCATION.md` (document standalone CSV/JSON execution path)
  - `scripts/install_skill.py` (include standalone script(s) in `PORTABLE_EXTRA_FILES` / `validate_skill_package()`)
  - Packaging tests (`tests/unit/test_claude_packaging_phase15_2.py`, `tests/integration/test_phase15_6_e2e_and_packaging.py`)

---

## 3. Testing Strategy

1. **Stdlib Isolation Test**: Execute the extracted ZIP script using `python -I` (isolated mode, no site-packages, no `src/` on `PYTHONPATH`) to prove zero third-party dependencies.
2. **Numerical Parity Tests**: Compare standalone indicator and strategy outputs against `src/trademind/intelligence/` on identical OHLCV fixtures (tolerance `<= 1e-9`).
3. **Multi-Market Fixture Tests**: Validate CSV/JSON ingestion, gap handling, and sizing behavior for `crypto`, `forex`, `equity`, `index`, and `commodity` datasets.
4. **Safety & `NO_TRADE` Tests**: Verify insufficient bars, corrupted prices, `risk_reward < 1.5`, or missing equity/contract inputs never fabricate levels or sizes.
5. **Security & Packaging Tests**: Run `scripts/secret_scan.py`, `validate_skill_package()`, `ruff`, `mypy`, and full `pytest` suite.

---

## 4. Implementation Order for Phases 23–28

1. **Phase 23 — Standalone OHLCV Ingestion & Validation**: Stdlib CSV/JSON parser, column aliases, UTC normalization, and 5-market gap/quality checks.
2. **Phase 24 — Standalone Indicators, Structure & Strategy Parity**: Stdlib indicator/structure/strategy evaluator + parity tests against `src/trademind/intelligence/`.
3. **Phase 25 — Standalone Signal, Risk Sizing & JSON CLI**: `LONG`/`SHORT`/`NO_TRADE` decision gate, R:R & risk-sizing calculations, `--json` CLI output.
4. **Phase 26 — Skill Instructions & Mode A/B/C Routing**: Update `SKILL.md` and add `docs/STANDALONE_ANALYSIS_GUIDE.md` while preserving screenshot analysis.
5. **Phase 27 — Skill ZIP Packaging & Secret-Scan Integration**: Bundle standalone script into `trademind-ai/scripts/` inside `dist/trademind-ai-skill.zip` and verify exclusion of `.env*` and `__pycache__`.
6. **Phase 28 — End-to-End Verification & Claude Acceptance Checklist**: Isolated `python -I` E2E tests across all 5 markets + full quality suite (`ruff`, `mypy`, `pytest`, `secret_scan.py`) + manual Claude Web checklist.
