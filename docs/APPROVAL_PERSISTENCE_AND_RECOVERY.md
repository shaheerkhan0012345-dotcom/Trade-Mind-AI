# Approval Persistence, Audit History & Restart Recovery

TradeMind AI persists manual approval state, audit history, and execution reconciliation using its existing atomic JSON architecture (`src/trademind/execution/approval.py`) without introducing a second database.

---

## 1. Storage Files & Schema

- `data/signal_approvals.json` (`_ApprovalStoreSnapshot`, `schema_version=1`):
  - `proposals`: `dict[str, SignalReviewProposal]` (with `proposal_id`, `proposal_version`, `signal_id`, locked `proposed_order`, `order_params_hash`, `execution_attempts`, `execution_result`, `failure_reason`).
  - `audit_log`: `list[ApprovalAuditEntry]` (with `approval_id`, `signal_id`, `user_action`, `timestamp`, `approved_proposal_version`, `execution_mode`, `previous_state`, `new_state`, `reason`, `execution_request_id`).
- `data/signal_approvals.json.bak`: automatic backup written prior to atomic `.tmp` -> `os.replace(...)` swap.
- `data/signal_approvals.audit.jsonl`: append-only JSONL audit log written on every proposal creation and state transition.

---

## 2. Restart Recovery & Uncertain Execution Reconciliation

Call `ApprovalWorkflowStore.recover_on_restart(paper_engine=..., sandbox_coordinator=..., now=...)` on startup:

1. **Expiration**: Any `PENDING_REVIEW` or `APPROVED` proposal with `expires_at <= now` (UTC) transitions to `EXPIRED`.
2. **Uncertain Execution (`EXECUTION_REQUESTED`)**: Never resubmitted blindly. If confirmed in `PaperTradingEngine._executed_signal_ids` or `SandboxExecutionCoordinator`, transitions to `EXECUTED` (`RECOVER_EXECUTED`); otherwise transitions to `FAILED` (`RECOVER_UNCERTAIN_FAILED`).
3. **Corruption Recovery**: If `signal_approvals.json` is truncated or corrupted, `_load()` automatically falls back to `signal_approvals.json.bak`.

---

## 3. Conversational History Access

`ConversationalApprovalHandler` supports:
- `"Show pending signals."`
- `"Show recent approvals."`
- `"Show rejected signals."`
- `"Show expired proposals."`
- `"Show execution history."`
- `"Explain the status of signal SIG-123."`
