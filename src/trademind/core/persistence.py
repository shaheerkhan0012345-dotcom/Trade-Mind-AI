"""Phase 20.3: Atomic JSON persistence, schema versioning/migration, and backup/recovery."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.exceptions import TradeMindError

CURRENT_SCHEMA_VERSION = 1

_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.RLock] = {}


class PersistenceError(TradeMindError):
    """Raised on atomic write, corrupted JSON, schema incompatibility, or backup failure."""


def _lock_for(path: Path) -> threading.RLock:
    resolved = path.resolve()
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[resolved] = lock
        return lock


def atomic_write_text(path: Path, payload: str, *, create_backup: bool = True) -> None:
    """Atomically write UTF-8 text using a temp file, fsync, optional .bak, and os.replace."""
    lock = _lock_for(path)
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        if create_backup and path.is_file():
            bak_path = path.with_suffix(f"{path.suffix}.bak")
            bak_tmp = path.with_suffix(
                f"{path.suffix}.bak.tmp.{os.getpid()}.{threading.get_ident()}"
            )
            try:
                bak_tmp.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
                os.replace(bak_tmp, bak_path)
            except Exception:
                bak_tmp.unlink(missing_ok=True)

        tmp_path = path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}.{threading.get_ident()}")
        try:
            with tmp_path.open("w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, path)
        except Exception as exc:
            tmp_path.unlink(missing_ok=True)
            raise PersistenceError(
                f"Atomic write failed for {path.name}: {exc}",
                context={"path": str(path)},
            ) from exc


def safe_read_json(path: Path, *, fallback_to_backup: bool = True) -> Any:
    """Read and parse JSON, falling back to .bak if primary is corrupted."""
    lock = _lock_for(path)
    with lock:
        candidates = [path]
        if fallback_to_backup:
            candidates.append(path.with_suffix(f"{path.suffix}.bak"))

        last_err: Exception | None = None
        found_any = False
        for cand in candidates:
            if not cand.is_file():
                continue
            found_any = True
            try:
                return json.loads(cand.read_text(encoding="utf-8"))
            except Exception as exc:
                last_err = exc

        if not found_any:
            raise FileNotFoundError(f"Persisted JSON file not found: {path}")
        raise PersistenceError(
            f"Corrupted JSON in {path.name} (and backup unavailable/corrupted).",
            context={"path": str(path), "error": str(last_err)},
        ) from last_err


def migrate_versioned_dict(
    data: dict[str, Any],
    *,
    expected_version: int = CURRENT_SCHEMA_VERSION,
    migrators: dict[int, Callable[[dict[str, Any]], dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Validate and upgrade a versioned JSON dict; fail closed on incompatible future versions."""
    raw_ver = data.get("schema_version", 0)
    if not isinstance(raw_ver, int) or raw_ver < 0:
        raise PersistenceError(
            "Invalid schema_version field in persisted record.",
            context={"schema_version": raw_ver},
        )
    if raw_ver > expected_version:
        raise PersistenceError(
            f"Incompatible schema_version {raw_ver} > supported {expected_version}.",
            context={"found": raw_ver, "supported": expected_version},
        )

    cur = dict(data)
    ver = raw_ver
    while ver < expected_version:
        if migrators and ver in migrators:
            cur = migrators[ver](cur)
        ver += 1
        cur["schema_version"] = ver
    return cur


class BackupManifest(BaseModel):
    """Checksum manifest for validating state backups."""

    schema_version: int = CURRENT_SCHEMA_VERSION
    created_at: datetime
    source_dir: str
    files_sha256: dict[str, str] = Field(default_factory=dict)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


class BackupManager:
    """Creates, validates (SHA-256), and restores non-secret state JSON backups."""

    EXCLUDED_NAMES = frozenset({".env", ".env.local", "secrets.json", "credentials.json"})

    def create_backup(self, source_dir: str | Path, backup_dir: str | Path) -> BackupManifest:
        src = Path(source_dir)
        dst = Path(backup_dir)
        if not src.is_dir():
            raise PersistenceError(
                "Backup source directory does not exist.", context={"src": str(src)}
            )
        dst.mkdir(parents=True, exist_ok=True)

        checksums: dict[str, str] = {}
        for file_path in sorted(src.rglob("*.json")):
            if file_path.name.lower() in self.EXCLUDED_NAMES:
                continue
            rel = file_path.relative_to(src).as_posix()
            out_path = dst / rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file_path, out_path)
            checksums[rel] = _sha256_file(out_path)

        manifest = BackupManifest(
            created_at=datetime.now(tz=UTC),
            source_dir=str(src),
            files_sha256=checksums,
        )
        atomic_write_text(
            dst / "manifest.json",
            manifest.model_dump_json(indent=2),
            create_backup=False,
        )
        return manifest

    def validate_backup(self, backup_dir: str | Path) -> BackupManifest:
        bdir = Path(backup_dir)
        manifest_path = bdir / "manifest.json"
        if not manifest_path.is_file():
            raise PersistenceError("Backup manifest.json missing.", context={"dir": str(bdir)})
        manifest = BackupManifest.model_validate(
            safe_read_json(manifest_path, fallback_to_backup=False)
        )
        for rel, expected_hash in manifest.files_sha256.items():
            fpath = bdir / rel
            if not fpath.is_file():
                raise PersistenceError(
                    f"Backup file missing: {rel}", context={"backup_dir": str(bdir)}
                )
            actual_hash = _sha256_file(fpath)
            if actual_hash != expected_hash:
                raise PersistenceError(
                    f"Backup corruption detected for {rel} (SHA-256 mismatch).",
                    context={"file": rel},
                )
        return manifest

    def restore_backup(self, backup_dir: str | Path, target_dir: str | Path) -> BackupManifest:
        manifest = self.validate_backup(backup_dir)
        bdir = Path(backup_dir)
        tdir = Path(target_dir)
        for rel in manifest.files_sha256:
            src_file = bdir / rel
            dst_file = tdir / rel
            atomic_write_text(
                dst_file,
                src_file.read_text(encoding="utf-8"),
                create_backup=True,
            )
        return manifest
