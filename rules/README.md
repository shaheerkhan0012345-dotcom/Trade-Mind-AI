# TradeMind AI — Rules Directory (Layer 1)

This directory houses the deterministic rulebooks that govern how TradeMind AI
analyzes markets, qualifies trade signals, and enforces risk management.

## Planned Rulebooks (Phase 1)

- `analysis_rules.md` — Mandatory top-down analysis sequence, regime
  classification requirements, and evidence standards (no fabricated data).
- `signal_generation_rules.md` — Minimum confluence thresholds, invalidation
  criteria, and required fields for a valid `TradeSignal`.
- `risk_management_rules.md` — Hard risk caps (per-trade risk, daily drawdown,
  open position limits, minimum R:R ratio, mandatory stop-loss, and macro event
  blackout rules).
