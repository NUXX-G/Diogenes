"""Cliente MCP de diogenes-core hacia hands-mcp (HTTP en 127.0.0.1 con token)."""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any, Protocol

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from core.llm.base import ToolSpec


class ToolBackend(Protocol):
    async def tools(self) -> list[ToolSpec]: ...

    async def call(self, name: str, arguments: dict[str, Any]) -> str: ...


class McpTools:
    """Envuelve un `mcp.Client` ya conectado. Para tests se le pasa un cliente en proceso."""

    def __init__(self, client: Client) -> None:
        self._client = client

    async def tools(self) -> list[ToolSpec]:
        listed = await self._client.list_tools()
        return [ToolSpec(t.name, t.description or "", dict(t.input_schema)) for t in listed.tools]

    async def call(self, name: str, arguments: dict[str, Any]) -> str:
        result = await self._client.call_tool(name, arguments)
        text = "\n".join(block.text for block in result.content if isinstance(block, TextContent))
        return f"ERROR: {text}" if result.is_error else text


async def connect_hands(stack: AsyncExitStack, url: str, token: str) -> McpTools:
    # tiempos recomendados por MCP: una acción del navegador puede tardar bastante más que los 5 s por defecto
    timeout = httpx2.Timeout(30.0, read=300.0)
    http = await stack.enter_async_context(
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=timeout, trust_env=False)
    )
    client = await stack.enter_async_context(Client(streamable_http_client(url, http_client=http)))
    return McpTools(client)
