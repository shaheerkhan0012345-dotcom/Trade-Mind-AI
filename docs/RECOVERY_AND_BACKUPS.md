# TradeMind AI — Persistence, Backup, and Recovery Guide (Phase 20.3)

## 1. Persistent Stores & Atomic Write Guarantees

All critical state stores use atomic temp-file + `os.fsync()` + `os.replace()` with `.bak` fallback and per-path `RLock` synchronization ([persistence.py](file:///c:/Users/shahe/OneDrive/Desktop/Trade%20Mind%20Ai/src/trademind/core/persistence.py)):

- `ApprovalWorkflowStore` (`data/signal_approvals.json`): proposals, approval decisions, immutable `ApprovalAuditEntry` log, and `recover_on_restart()`.
- `PaperTradingEngine` (`data/paper_state.json`): cash balance, open positions, closed orders, and trade history.
- `SignalTracker` (`data/signals.json`): signal lifecycle records and forward outcomes.
- `SandboxExecutionCoordinator` (`data/sandbox_orders.json`): pre-submission persisted order records, partial fills, and reconciliation state.
- `ProviderHealthTracker` (`data/provider_health.json`): provider health, failure counters, and latency snapshots.
- `ReproducibilityStore`, `BacktestStore`, `ResearchStore`, `UnifiedResearchStore`: versioned (`schema_version = 1`) atomic JSON stores with `.bak` fallback.

## 2. Schema Versioning & Migration

- `migrate_versioned_dict()` upgrades unversioned (`schema_version = 0`) payloads to `CURRENT_SCHEMA_VERSION = 1` via registered migrators.
- Incompatible future versions (`schema_version > CURRENT_SCHEMA_VERSION`) fail closed with `PersistenceError`.

## 3. Backup, Validation, and Restore (`BackupManager`)

```powershell
# Create a checksummed backup of data/ excluding .env and credential files
.\.venv\Scripts\python.exe -c "from trademind.core.persistence import BackupManager; m = BackupManager().create_backup('data', 'backups/latest'); print(len(m.files_sha256), 'files backed up')"

# Validate SHA-256 checksums before restoring
.\.venv\Scripts\python.exe -c "from trademind.core.persistence import BackupManager; BackupManager().validate_backup('backups/latest'); print('BACKUP_VALID')"

# Restore atomically into data/
.\.venv\Scripts\python.exe -c "from trademind.core.persistence import BackupManager; BackupManager().restore_backup('backups/latest', 'data'); print('RESTORE_COMPLETE')"
```

## 4. Crash & Duplicate Execution Recovery

- `ApprovalWorkflowStore.recover_on_restart()` expires stale `PENDING_REVIEW` proposals, flags `EXECUTION_REQUESTED` uncertain states without blindly resubmitting, and preserves `APPROVED` unexecuted records.
- `SandboxExecutionCoordinator` persists `SandboxOrderRecord` before/with broker submission and reconciles partial fills and terminal statuses by provider order ID without duplicate submission.
