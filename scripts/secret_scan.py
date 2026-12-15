"""Automated secret and sensitive-configuration scanner for TradeMind AI.

Scans repository files (tracked or working tree) and portable skill ZIPs for:
- Sensitive filenames (.env, .env.*, private key files, credential dumps)
- API keys and access tokens
- Private keys (PEM/OpenSSH/PGP)
- Passwords and embedded URL credentials
- Sensitive/unsafe execution configuration values

Never prints discovered secret values in output; reports only file path,
finding category, and remediation instructions.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

DEFAULT_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
        "node_modules",
        "data",
    }
)

BINARY_SUFFIXES = frozenset(
    {
        ".pyc",
        ".pyo",
        ".pyd",
        ".so",
        ".dll",
        ".exe",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".sqlite",
        ".db",
    }
)

SENSITIVE_EXACT_FILENAMES = frozenset(
    {
        ".env",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
        "credentials.json",
        "secrets.json",
        "service-account.json",
    }
)

SENSITIVE_FILE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".kdbx")

PLACEHOLDER_MARKERS = (
    "your_",
    "placeholder",
    "example",
    "changeme",
    "replace_with",
    "dummy",
    "fake",
    "mock",
    "sample",
    "test_",
    "xxx",
    "<",
    ">",
    "${",
    "{{",
)

_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "PRIVATE_KEY",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
        "Remove private key material from the repository and rotate the compromised key.",
    ),
    (
        "API_KEY_OR_TOKEN",
        re.compile(
            r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
            r"|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}"
            r"|sk-[A-Za-z0-9]{20,}|sk_live_[A-Za-z0-9]{16,}"
            r"|xox[baprs]-[A-Za-z0-9-]{16,}|AIza[0-9A-Za-z_-]{35})"
        ),
        "Remove the hardcoded API key/token, move it to .env (untracked), and revoke/rotate it.",
    ),
    (
        "EMBEDDED_CREDENTIAL",
        re.compile(r"https?://[^\s:/?#]+:[^\s@/?#]+@[^\s/?#]+"),
        (
            "Remove embedded username:password from the URL and load credentials "
            "from environment variables."
        ),
    ),
)

_CONFIG_ASSIGNMENT_RE = re.compile(
    r"""(?ix)
    ^\s*(?:export\s+)?
    ([A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|PASSWORD|PASSPHRASE|CLIENT_SECRET|BEARER_TOKEN|API_SECRET)[A-Z0-9_]*)
    \s*[:=]\s*
    (["']?)([^"'\s#]+)\2
    """
)

_PY_STRING_ASSIGNMENT_RE = re.compile(
    r"""(?ix)
    ^\s*
    ([A-Z0-9_]*(?:API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PRIVATE_KEY|PASSWORD|PASSPHRASE|CLIENT_SECRET|BEARER_TOKEN|API_SECRET)[A-Z0-9_]*)
    \s*=\s*
    (["'])([^"'\s#]+)\2
    """
)

_UNSAFE_EXEC_RE = re.compile(
    r"""(?ix)
    ^\s*(?:export\s+)?
    (TRADEMIND_EXECUTION__MODE\s*=\s*live
    |TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED\s*=\s*true)\b
    """
)


@dataclass(frozen=True, slots=True)
class SecretFinding:
    """Redacted finding emitted by the secret scanner."""

    file_path: str
    category: str
    remediation: str


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    if not lowered or lowered in {"true", "false", "none", "null", "unset", "paper"}:
        return True
    if any(marker in lowered for marker in PLACEHOLDER_MARKERS):
        return True
    return bool(len(set(lowered)) <= 2 and len(lowered) >= 4)


def _scan_filename(rel_path: str, *, allow_env_example: bool) -> list[SecretFinding]:
    name = Path(rel_path).name
    findings: list[SecretFinding] = []
    if name in SENSITIVE_EXACT_FILENAMES:
        findings.append(
            SecretFinding(
                file_path=rel_path,
                category="SENSITIVE_FILENAME",
                remediation=(
                    "Remove sensitive credential/environment file and ensure it is gitignored."
                ),
            )
        )
    elif name.startswith(".env.") and not (allow_env_example and name == ".env.example"):
        findings.append(
            SecretFinding(
                file_path=rel_path,
                category="SENSITIVE_FILENAME",
                remediation=(
                    "Remove environment file from the distributable/repository and keep "
                    "secrets in local .env only."
                ),
            )
        )
    elif name.lower().endswith(SENSITIVE_FILE_SUFFIXES):
        findings.append(
            SecretFinding(
                file_path=rel_path,
                category="SENSITIVE_FILENAME",
                remediation=(
                    "Remove key/certificate file and store cryptographic material outside the repo."
                ),
            )
        )
    return findings


def scan_text_content(
    rel_path: str,
    text: str,
    *,
    check_unsafe_exec_config: bool = True,
) -> list[SecretFinding]:
    """Scan text content for secret patterns without returning secret values."""
    findings: list[SecretFinding] = []
    seen: set[tuple[str, str]] = set()

    def _add(category: str, remediation: str) -> None:
        key = (rel_path, category)
        if key not in seen:
            seen.add(key)
            findings.append(
                SecretFinding(file_path=rel_path, category=category, remediation=remediation)
            )

    for line in text.splitlines():
        if "secret-scan: ignore" in line:
            continue
        for category, pattern, remediation in _TOKEN_PATTERNS:
            if pattern.search(line):
                _add(category, remediation)

        is_python = Path(rel_path).suffix.lower() == ".py"
        assign_re = _PY_STRING_ASSIGNMENT_RE if is_python else _CONFIG_ASSIGNMENT_RE
        assign_match = assign_re.match(line)
        if assign_match:
            val = assign_match.group(3)
            if len(val) >= 8 and not _is_placeholder(val):
                _add(
                    "PASSWORD_OR_SECRET",
                    (
                        "Replace hardcoded secret/password with an empty placeholder and "
                        "load via environment variables."
                    ),
                )

        if check_unsafe_exec_config and _UNSAFE_EXEC_RE.match(line):
            _add(
                "UNSAFE_EXECUTION_CONFIG",
                (
                    "Keep TRADEMIND_EXECUTION__MODE=paper and "
                    "TRADEMIND_EXECUTION__LIVE_TRADING_ENABLED=false."
                ),
            )

    return findings


def scan_directory(
    root: Path,
    *,
    include_env_files: bool = False,
    ignore_test_fixtures: bool = True,
) -> list[SecretFinding]:
    """Scan a directory tree for sensitive filenames and secret contents."""
    findings: list[SecretFinding] = []
    root = root.resolve()

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        parts = set(rel.parts[:-1])
        if parts & DEFAULT_IGNORED_DIRS:
            continue
        rel_posix = rel.as_posix()

        if not include_env_files and rel.name == ".env":
            # Local .env is gitignored; still report if explicitly requested.
            continue

        findings.extend(_scan_filename(rel_posix, allow_env_example=True))

        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        if ignore_test_fixtures and rel.parts and rel.parts[0] == "tests":
            continue

        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        is_env_example = rel.name == ".env.example"
        findings.extend(
            scan_text_content(
                rel_posix,
                text,
                check_unsafe_exec_config=is_env_example or rel.suffix == ".env",
            )
        )

    return findings


def scan_zip_archive(zip_path: Path) -> list[SecretFinding]:
    """Scan a portable skill ZIP archive for sensitive filenames and secret contents."""
    findings: list[SecretFinding] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in sorted(zf.infolist(), key=lambda i: i.filename):
            if info.is_dir():
                continue
            name = info.filename
            findings.extend(_scan_filename(name, allow_env_example=False))
            if Path(name).suffix.lower() in BINARY_SUFFIXES:
                continue
            try:
                text = zf.read(name).decode("utf-8")
            except (UnicodeDecodeError, KeyError):
                continue
            findings.extend(scan_text_content(name, text, check_unsafe_exec_config=True))
    return findings


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for automated secret scanning."""
    parser = argparse.ArgumentParser(description="Scan TradeMind AI repo or skill ZIP for secrets.")
    parser.add_argument("--root", type=Path, default=Path("."), help="Repository root to scan.")
    parser.add_argument(
        "--zip", type=Path, default=None, help="Optional skill ZIP archive to scan."
    )
    parser.add_argument(
        "--include-local-env",
        action="store_true",
        help="Include untracked local .env filename in scan results.",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args(argv)

    findings = scan_directory(args.root, include_env_files=args.include_local_env)
    if args.zip is not None:
        findings.extend(scan_zip_archive(args.zip))

    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        if not findings:
            print("Secret scan passed: 0 findings.")
        else:
            print(f"Secret scan found {len(findings)} issue(s):")
            for item in findings:
                print(f"- [{item.category}] {item.file_path}: {item.remediation}")

    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
