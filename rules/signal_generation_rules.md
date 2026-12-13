# Signal Generation Rules (Layer 1)

1. **Three Valid Decisions**: Emit `LONG`, `SHORT`, or `NO_TRADE`. Returning `NO_TRADE` is mandatory whenever requirements fail.
2. **Complete 22-Field Specification**: Every actionable signal must include entry, stop-loss, TP1/TP2/TP3, R:R, position size, risk amount, invalidation conditions, expiry, and data limitations.
3. **Minimum Risk-Reward**: Reject any setup with `risk_reward < min_risk_reward_ratio` (default `1.5`).
4. **Tier-1 Event Blackout**: Block short-term directional signals inside high-impact macro event windows (FOMC, CPI, NFP, ECB).
5. **Honest Confidence**: Confidence scores reflect multi-factor evidence alignment only—never label them as calibrated historical win probability.
