"""Real MCP runtime verification against installed mcp>=2.0 (or mcp<2) server."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from trademind.core.runtime import initialize_runtime_storage, verify_optional_mcp_available
from trademind.mcp.interface import TradeMindToolInterface
from trademind.mcp.server import create_mcp_server


@pytest.mark.integration
def test_real_mcp_server_registration_schemas_invocation_and_shutdown(tmp_path: Path) -> None:
    mcp_status = verify_optional_mcp_available()
    if not mcp_status["mcp_installed"]:
        pytest.skip("Optional 'mcp' extra not installed.")

    state_dir = initialize_runtime_storage(tmp_path / "data")
    iface = TradeMindToolInterface(state_dir=state_dir)
    server = create_mcp_server(interface=iface)

    def _extract(res: object) -> dict[str, object]:
        content = getattr(res, "content", res)
        return json.loads(content[0].text)  # type: ignore[index, no-any-return]

    async def _exercise() -> None:
        tools = await server.list_tools()
        names = {t.name for t in tools}
        assert len(tools) == len(iface.EXPOSED_TOOLS) == 28
        for expected in iface.EXPOSED_TOOLS:
            assert expected in names
        for tool in tools:
            schema = getattr(tool, "input_schema", getattr(tool, "inputSchema", None))
            assert schema is not None

        # Real execution of get_runtime_health through MCP server.call_tool
        health_payload = _extract(await server.call_tool("get_runtime_health", {}))
        assert health_payload["success"] is True
        assert health_payload["result"]["runtime_ready"] is True  # type: ignore[index]

        # Real execution of get_backtest_results
        bt_payload = _extract(await server.call_tool("get_backtest_results", {}))
        assert bt_payload["success"] is True
        assert bt_payload["result"]["count"] == 0  # type: ignore[index]

        # Input validation / safe error handling on negative price
        err_payload = _extract(
            await server.call_tool(
                "submit_approved_paper_order",
                {"signal_id": "SIG-BAD", "current_price": -10.0},
            )
        )
        assert err_payload["success"] is False

    asyncio.run(_exercise())

    # Shutdown and clean restart
    iface.close()
    iface2 = TradeMindToolInterface(state_dir=state_dir)
    server2 = create_mcp_server(interface=iface2)
    assert server2 is not None
    iface2.close()
