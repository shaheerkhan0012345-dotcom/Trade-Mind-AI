"""Phase 21.3: Runtime initialization, storage verification, and separated health reporting."""

from __future__ import annotations

import importlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from trademind.core.config import Settings, get_settings
from trademind.core.persistence import PersistenceError
from trademind.execution.monitoring.scheduler import ProviderHealthState, ProviderHealthTracker


class RuntimeHealthReport(BaseModel):
    """Differentiates local runtime readiness from external provider connectivity."""

    checked_at: datetime
    runtime_ready: bool
    config_loaded: bool
    storage_available: bool
    storage_dir: str
    required_modules_available: bool
    missing_modules: list[str] = Field(default_factory=list)
    execution_mode: str
    live_trading_enabled: bool
    providers_configured: list[str] = Field(default_factory=list)
    provider_statuses: list[ProviderHealthState] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


_REQUIRED_MODULES: tuple[str, ...] = (
    "httpx",
    "pydantic",
    "pydantic_settings",
    "trademind.core.config",
    "trademind.intelligence.unified_signal",
    "trademind.execution.approval",
    "trademind.execution.gate",
    "trademind.execution.backtest",
    "trademind.mcp.interface",
)


def initialize_runtime_storage(state_dir: str | Path = "data") -> Path:
    """Create required runtime persistence directories and verify write access."""
    base = Path(state_dir)
    subdirs = (
        base,
        base / "backtests",
        base / "research",
        base / "reproducibility",
    )
    try:
        for d in subdirs:
            d.mkdir(parents=True, exist_ok=True)
        probe = base / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except Exception as exc:
        raise PersistenceError(
            f"Runtime storage directory is not writable: {exc}",
            context={"state_dir": str(base)},
        ) from exc
    return base


def check_runtime_health(
    *,
    state_dir: str | Path = "data",
    settings: Settings | None = None,
) -> RuntimeHealthReport:
    """Verify runtime config, storage, required modules, and configured providers."""
    cfg_ok = True
    cfg: Settings | None = settings
    notes: list[str] = []
    if cfg is None:
        try:
            cfg = get_settings()
        except Exception as exc:
            cfg_ok = False
            notes.append(f"Configuration load failed: {exc}")

    storage_ok = True
    try:
        initialize_runtime_storage(state_dir)
    except Exception as exc:
        storage_ok = False
        notes.append(str(exc))

    missing_mods: list[str] = []
    for mod in _REQUIRED_MODULES:
        try:
            importlib.import_module(mod)
        except Exception:
            missing_mods.append(mod)

    configured: list[str] = []
    if cfg is not None:
        if cfg.market_data.provider != "none":
            configured.append(f"market_data:{cfg.market_data.provider}")
        if cfg.news.provider != "none":
            configured.append(f"news:{cfg.news.provider}")
        if cfg.calendar.provider != "none":
            configured.append(f"calendar:{cfg.calendar.provider}")
        if cfg.execution.sandbox_enabled:
            configured.append(f"sandbox:{cfg.execution.sandbox_broker}")

    tracker = ProviderHealthTracker(Path(state_dir) / "provider_health.json")
    prov_states = tracker.list_states()

    exec_mode = cfg.execution.mode if cfg is not None else "unknown"
    live_enabled = cfg.execution.live_trading_enabled if cfg is not None else False
    runtime_ready = cfg_ok and storage_ok and not missing_mods

    if not configured:
        notes.append(
            "Runtime is healthy, but no external market-data/news providers are configured "
            "beyond public/offline defaults."
        )

    return RuntimeHealthReport(
        checked_at=datetime.now(tz=UTC),
        runtime_ready=runtime_ready,
        config_loaded=cfg_ok,
        storage_available=storage_ok,
        storage_dir=str(Path(state_dir)),
        required_modules_available=not missing_mods,
        missing_modules=missing_mods,
        execution_mode=exec_mode,
        live_trading_enabled=live_enabled,
        providers_configured=configured,
        provider_statuses=prov_states,
        notes=notes,
    )


def verify_optional_mcp_available() -> dict[str, Any]:
    """Report whether the optional `mcp` package (v1 FastMCP or v2 MCPServer) is installed."""
    for mod in ("mcp.server.mcpserver", "mcp.server.fastmcp"):
        try:
            importlib.import_module(mod)
            return {"mcp_installed": True, "backend": mod}
        except ImportError:
            continue
    return {
        "mcp_installed": False,
        "install_hint": 'pip install -e ".[mcp]"',
    }
