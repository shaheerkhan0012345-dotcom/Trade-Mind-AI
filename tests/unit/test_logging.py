"""Unit tests for logging and secret redaction."""

from __future__ import annotations

import io
import json
import logging

import pytest

from trademind.core.config import LoggingSettings
from trademind.core.logging import SecretRedactionFilter, configure_logging


@pytest.mark.unit
def test_secret_redaction_filter_masks_secrets() -> None:
    flt = SecretRedactionFilter(secrets=["secret-abc-999"])
    record = logging.LogRecord(
        name="trademind.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Connecting with key=%s",
        args=("secret-abc-999",),
        exc_info=None,
    )
    assert flt.filter(record) is True
    assert "secret-abc-999" not in record.getMessage()
    assert SecretRedactionFilter.REDACTED in record.getMessage()


@pytest.mark.unit
def test_json_logging_format(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr("sys.stdout", stream)

    logger = configure_logging(
        LoggingSettings(level="INFO", format="json", redact_secrets=True),
        secrets=["top-secret"],
    )
    logger.info("Initialized provider with token=top-secret")

    output = stream.getvalue().strip()
    payload = json.loads(output)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "trademind"
    assert "top-secret" not in payload["message"]
    assert "***REDACTED***" in payload["message"]
