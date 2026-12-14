# TradeMind AI — Manual Signal Review & Approval Workflow (Phase 14.3)

## 1. Signal Review Lifecycle
`ANALYZED` → `SIGNAL_GENERATED` → `PENDING_REVIEW` → `APPROVED` / `REJECTED` → `EXECUTION_REQUESTED` → `EXECUTED` / `FAILED`  
Terminal guard states: `EXPIRED`, `CANCELLED`, `INVALIDATED`.

- `NO_TRADE` signals never create executable proposals.
- Casual remarks (`"looks good"`, `"interesting"`, `"analyze this"`) never trigger execution.

## 2. Conversational Commands
```powershell
python -m trademind skill --query "Review pending signals." --state-dir data --offline
python -m trademind skill --query "Approve signal SIG-123 for paper execution." --state-dir data
python -m trademind skill --query "Reject signal SIG-123." --state-dir data --offline
python -m trademind skill --query "Cancel signal SIG-123." --state-dir data --offline
python -m trademind skill --query "View approval history." --state-dir data --offline
```

## 3. Pre-Execution Safety Gates
Before executing any `APPROVED` proposal, `ApprovalWorkflowStore.execute_approved()` verifies:
1. State is `APPROVED`.
2. Current UTC time `<= expires_at` (otherwise transitions to `EXPIRED`).
3. `order_params_hash` matches locked `ProposedOrderParams` (otherwise transitions to `INVALIDATED`).
4. Fresh market data and price within stop-loss & 5% drift bounds (otherwise `INVALIDATED`).
5. `RiskManagementEngine` sizing & portfolio checks pass.
6. Paper mode executes simulated orders via `PaperTradingEngine`; live mode remains disabled by default (`TRADEMIND_EXECUTION__MODE=paper`, `TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false`) and requires explicit live configuration, separate confirmation, and a connected broker adapter.
