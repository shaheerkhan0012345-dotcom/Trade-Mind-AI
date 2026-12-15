# Trade Proposal & Risk Presentation

`TradeProposalBuilder` and `render_trade_proposal` (`src/trademind/execution/proposal_presenter.py`) build and format evidence-based `DetailedTradeProposal` records for manual user review before any approval or execution.

---

## 1. Calculation Sources

- **Position Sizing & Risk**: Delegated to `RiskManagementEngine.calculate_position_size(...)` (`src/trademind/intelligence/signals/risk.py`) — never duplicated.
- **Market Session Status**: `detect_market_session(...)` (`src/trademind/intelligence/market_data/markets.py`).
- **Contract & Precision Specs**: `get_market_contract_spec(symbol, market)`:
  - **Crypto**: `0.0001` step, `0.01` tick, `units`.
  - **Forex**: `0.01` lot step, `0.0001` (`0.01` JPY) pip/tick, `100,000` lot units, `lots`.
  - **Equities**: whole-share `1.0` step, `0.01` tick, `shares`.
  - **Indices**: supported tradable contracts (`SPY`, `QQQ`, `ES` x50, `NQ` x20); non-tradable cash indices (`SPX`, `NDX`, `DJI`) are flagged as unsupported contracts.
  - **Commodities**: `GC` (x100), `SI` (x5000), `CL` (x1000), `NG` (x10000), `contracts`.

---

## 2. Proposal Structure & Approval Boundaries

`DetailedTradeProposal` contains: `identification`, `market_information`, `trade_parameters`, `risk`, `evidence`, `warnings`, `status` (`"PENDING REVIEW"`), and `approval_boundary_note`.

- `NO_TRADE` signals, missing account balances, missing fee/slippage assumptions, invalid entry/stop/target relationships, unsupported contracts, and sub-minimum rounded quantities are rejected with `OrderValidationError`.
- Presenting a proposal never approves or executes an order, and all fee, slippage, risk, and target figures are explicitly labeled as estimates.
