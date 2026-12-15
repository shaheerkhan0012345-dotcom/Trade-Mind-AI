"""Centralized secret redaction and input-sanitization helpers."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REDACTED = "***REDACTED***"

_SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "api_secret",
        "secret",
        "secret_key",
        "password",
        "passwd",
        "token",
        "access_token",
        "refresh_token",
        "private_key",
        "authorization",
        "x-api-key",
        "apca-api-key-id",
        "apca-api-secret-key",
        "x-mbx-apikey",
        "broker_api_key",
        "broker_api_secret",
        "sandbox_api_key",
        "sandbox_api_secret",
    }
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"(?i)(Authorization\s*[:=]\s*['\"]?)([^'\"\s,;]+)"),
    re.compile(
        r"(?i)((?:api_?key|api_?secret|secret_?key|password|passwd|access_?token|"
        r"private_?key|apca-api-secret-key|x-mbx-apikey|x-api-key)\s*[:=]\s*['\"]?)([^'\"\s,&;]+)"
    ),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
)


def redact_secrets(text: str, *, extra_secrets: Iterable[str] = ()) -> str:
    """Redact known secret values and common credential/token patterns from text."""
    if not text:
        return text
    out = text
    for secret in extra_secrets:
        if secret and len(secret) >= 4 and secret in out:
            out = out.replace(secret, REDACTED)

    for idx, pat in enumerate(_SECRET_PATTERNS):
        out = pat.sub(rf"\1{REDACTED}", out) if idx in (0, 1, 2) else pat.sub(REDACTED, out)
    return out


def redact_value(value: Any, *, extra_secrets: Iterable[str] = ()) -> Any:
    """Recursively redact sensitive dictionary keys and string values."""
    if isinstance(value, str):
        return redact_secrets(value, extra_secrets=extra_secrets)
    if isinstance(value, dict):
        sanitized: dict[Any, Any] = {}
        for k, v in value.items():
            key_norm = str(k).strip().lower()
            if key_norm in _SENSITIVE_KEYS and v is not None and str(v) != "":
                sanitized[k] = REDACTED
            else:
                sanitized[k] = redact_value(v, extra_secrets=extra_secrets)
        return sanitized
    if isinstance(value, list):
        return [redact_value(item, extra_secrets=extra_secrets) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item, extra_secrets=extra_secrets) for item in value)
    return value
