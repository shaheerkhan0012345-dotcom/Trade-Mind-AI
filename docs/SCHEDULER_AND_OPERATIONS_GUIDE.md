# TradeMind AI — Scheduler & Operations Guide (Phase 13.6)

## Continuous Monitoring & CLI Commands

TradeMind AI provides a foreground non-overlapping scheduler (`MonitoringScheduler`) with persisted state (`scheduler_state.json`, `provider_health.json`, `operational_report.json`, `paper_state.json`, `signal_tracker.json`).

> **Note**: The scheduler runs continuously only while `monitor-start` (with `--max-cycles 0`) or a host service / Windows Scheduled Task is actively running.

### Start Monitoring (Foreground)
```powershell
# Run 1 cycle (analysis-only)
python -m trademind monitor-start --symbol BTCUSDT --market crypto --timeframe 1h --max-cycles 1

# Run continuous paper monitoring every 60s (simulated orders only)
python -m trademind monitor-start --symbol BTCUSDT --market crypto --timeframe 1h --interval 60 --max-cycles 0 --execute
```

### Stop Monitoring Gracefully
```powershell
python -m trademind monitor-stop --state-dir data
```

### Check Scheduler & Provider Health Status
```powershell
python -m trademind monitor-status --state-dir data
python -m trademind doctor
```
- `doctor` exits with code `0` when all configured/public providers return `CONNECTED` (unconfigured key-gated providers report `NOT_CONFIGURED`) or when `--offline` is passed, and exits with code `1` if any configured/public provider fails (`AUTHENTICATION_FAILED`, `RATE_LIMITED`, `UNAVAILABLE`, or `INVALID_RESPONSE`).

### Inspect / Export Operational & Performance Reports
```powershell
python -m trademind report --state-dir data --out data/exported_report.json
python -m trademind performance --state-dir data
```

## Logging & Secret Redaction
- Configure via `TRADEMIND_LOG__LEVEL`, `TRADEMIND_LOG__FORMAT` (`text` or `json`), `TRADEMIND_LOG__REDACT_SECRETS=true`, and optional `TRADEMIND_LOG__FILE_PATH` (rotating logs via `RotatingFileHandler`, default 5 MB x 5 backups).

## Crash Recovery
- `paper_state.json` and `signal_tracker.json` use atomic `.tmp` writes with `.bak` backups. If the primary JSON is corrupted, `load_state()` / `load()` falls back to `.bak` rather than silently resetting balances or erasing history.
