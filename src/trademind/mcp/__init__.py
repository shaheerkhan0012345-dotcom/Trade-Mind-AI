"""Optional Model Context Protocol (MCP) read-only research server and tools."""

from trademind.mcp.server import create_mcp_server
from trademind.mcp.tools import TradeMindMCPTools

__all__ = ["TradeMindMCPTools", "create_mcp_server"]
