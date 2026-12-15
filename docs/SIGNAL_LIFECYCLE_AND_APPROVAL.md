# Signal Lifecycle & Manual Approval Architecture

TradeMind AI strictly separates **signal generation**, **signal review**, **user approval**, **execution authorization**, and **actual execution**. Generating, discussing, or approving a signal never auto-executes a live trade.

---

## 1. Validated Lifecycle States (`ReviewLifecycleState`)

Implemented in `src/trademind/execution/approval.py`:

- `ANALYZED` -> `SIGNAL_GENERATED`
- `SIGNAL_GENERATED` -> `PENDING_REVIEW`, `INVALIDATED`
- `PENDING_REVIEW` -> `APPROVED`, `REJECTED`, `EXPIRED`, `CANCELLED`, `INVALIDATED`
- `APPROVED` -> `EXECUTION_REQUESTED`, `EXPIRED`, `CANCELLED`, `INVALIDATED`
- `EXECUTION_REQUESTED` -> `EXECUTED`, `FAILED`, `INVALIDATED`
- Terminal states (`REJECTED`, `EXECUTED`, `FAILED`, `EXPIRED`, `CANCELLED`, `INVALIDATED`) -> *(no outgoing transitions)*

`NO_TRADE` signals are blocked from entering `ApprovalWorkflowStore.create_proposal()`.

---

## 2. Signal Identity & Duplicate Prevention

Every `SignalReviewProposal` persists:
- `signal_id`, `market`, `instrument`, `direction`, `timeframe`
- `signal_timestamp`, `created_at`, `expires_at`
- `current_reference_price`, `strategy`, `state`
- Locked `proposed_order` (`ProposedOrderParams`) and SHA-256 `order_params_hash`

`ApprovalWorkflowStore` enforces uniqueness on `signal_id` and prevents duplicate active proposals (`PENDING_REVIEW`, `APPROVED`, `EXECUTION_REQUESTED`) for the same `(instrument, timeframe, direction, signal_timestamp)`. All state reads and mutations are protected by a `threading.RLock()` and written atomically via `.tmp` + `.bak` replacement.

---

## 3. Conversational Approval Boundaries

`ConversationalApprovalHandler` (`src/trademind/execution/conversational_approval.py`) supports:
- `"Show pending signals."`
- `"Review signal SIG-123."`
- `"Approve signal SIG-123."` (transitions `PENDING_REVIEW -> APPROVED` in `paper` mode only; `executed=False`)
- `"Reject signal SIG-123."`
- `"Cancel signal SIG-123."`
- `"Show signal history."`

Ambiguous statements (e.g. `"looks good"`) never trigger approval, and `live` approvals are blocked while `TRADEMIND_EXECUTION__MODE=paper` and `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`.

Additional conversational queries supported:
- `"Review SIG-123."`
- `"Explain the risks of SIG-123."`
- `"Approve SIG-123 for paper execution."`
- `"Why was SIG-123 rejected?"`
- `"What happened to my last approved signal?"`

---

## 4. Central Execution Gate & Limitations

- `ExecutionGate` (`src/trademind/execution/gate.py`) revalidates signal approval, expiry, `order_params_hash`, contract support, data freshness, price drift, risk limits, available balance, and conflicting positions immediately before `PaperTradingEngine` execution.
- **Known Limitations**: In-process `threading.RLock()` and atomic `os.replace` protect single-process writers; multi-process concurrent file access is not coordinated by an OS lock. Live execution remains disabled by default.
