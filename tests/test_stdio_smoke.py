from __future__ import annotations

import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters


@pytest.mark.asyncio
async def test_stdio_server_lists_tools() -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "inknowledge_mcp.server"],
        cwd=str(Path(__file__).resolve().parents[1]),
    )

    async with Client(params, read_timeout_seconds=10) as client:
        result = await client.list_tools()

    assert len(result.tools) == 47
    assert any(tool.name == "inknowledge_configuration_status" for tool in result.tools)
    assert any(tool.name == "inknowledge_search" for tool in result.tools)
    assert any(tool.name == "inknowledge_upload_document" for tool in result.tools)
    assert any(tool.name == "inknowledge_create_comment" for tool in result.tools)
    assert any(tool.name == "inknowledge_import_manifest" for tool in result.tools)
