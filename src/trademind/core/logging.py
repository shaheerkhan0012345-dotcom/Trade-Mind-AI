"""Standardized logging configuration with secret redaction."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from trademind.core.config import LoggingSettings


class SecretRedactionFilter(logging.Filter):
    """Redacts known secret strings from log messages."""

    REDACTED = "***REDACTED***"

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s]

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        rendered = record.getMessage()
        changed = False
        for secret in self._secrets:
            if secret in rendered:
                rendered = rendered.replace(secret, self.REDACTED)
                changed = True
        if changed:
            record.msg = rendered
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(
    settings: LoggingSettings | None = None,
    *,
    secrets: Iterable[str] = (),
) -> logging.Logger:
    """Configure root `trademind` logger according to LoggingSettings."""
    cfg = settings or LoggingSettings()
    logger = logging.getLogger("trademind")
    logger.setLevel(getattr(logging, cfg.level))
    logger.handlers.clear()
    logger.propagate = False

    formatter: logging.Formatter
    if cfg.format == "json":
        formatter = JsonFormatter()
    else:
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    redactor = SecretRedactionFilter(secrets) if cfg.redact_secrets else None
    if redactor is not None:
        handler.addFilter(redactor)

    logger.addHandler(handler)

    if cfg.file_path:
        log_path = Path(cfg.file_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=cfg.max_bytes,
            backupCount=cfg.backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        if redactor is not None:
            file_handler.addFilter(redactor)
        logger.addHandler(file_handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the `trademind` namespace."""
    if name.startswith("trademind"):
        return logging.getLogger(name)
    return logging.getLogger(f"trademind.{name}")
