"""
One MCP session, held open for the life of the process.

The only module that knows how a server is reached. Everything above it asks a
connection for its tools and calls one; nothing above it opens a transport.

Each session lives in a task of its own. The SDK's client keeps an anyio task
group open for as long as it is connected, and a task group must be left from
the task that entered it. The lifespan happens to start and stop in one task,
but a test fixture does not, and a reconnect would start a session from
whichever request noticed the old one had died. Owning the session in a
dedicated task makes all three the same: `open` starts the task, `close` asks it
to finish, and requests from any task call through it.

A call that fails because the connection broke is tried once more on a fresh
session. A call the server answered with an error is not: the server is up, and
asking again would get the same answer.
"""

import asyncio
from abc import ABC, abstractmethod
from contextlib import AsyncExitStack
from typing import Any

import httpx2
import mcp_types
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server
from mcp.shared.exceptions import MCPError

from app.common.logging.logging import logger

# How long a server has to answer the handshake before startup moves on.
CONNECT_TIMEOUT_SECONDS = 15.0
# How long one tool call may take. A hirer is watching a progress line while it
# runs, and a remote server that hangs should cost them seconds, not minutes.
CALL_TIMEOUT_SECONDS = 30.0


class ToolServerUnavailable(Exception):
    """The server could not be reached, or stopped being reachable."""


class ToolServerConnection(ABC):
    """A session with one server. Subclasses say how it is reached."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._client: Client | None = None
        self._failure: BaseException | None = None
        self._ready = asyncio.Event()
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._reconnecting = asyncio.Lock()

    @abstractmethod
    async def _connect(self, stack: AsyncExitStack) -> Client:
        """Enter a connected client on `stack`, which outlives the session."""

    async def open(self) -> None:
        """Connect, or raise ToolServerUnavailable saying why not."""
        self._ready, self._stop, self._failure = asyncio.Event(), asyncio.Event(), None
        self._task = asyncio.create_task(self._hold_session(), name=f"tool-server:{self.name}")
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                await self._ready.wait()
        except TimeoutError:
            await self.close()
            raise ToolServerUnavailable(f"{self.name} did not answer within {CONNECT_TIMEOUT_SECONDS:.0f}s")
        if self._client is None:
            raise ToolServerUnavailable(f"{self.name} could not be reached: {self._failure!r}")

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def list_tools(self) -> list[mcp_types.Tool]:
        client = self._connected()
        tools: list[mcp_types.Tool] = []
        cursor: str | None = None
        while True:
            page = await client.list_tools(cursor=cursor)
            tools.extend(page.tools)
            cursor = page.next_cursor
            if not cursor:
                return tools

    async def call(self, name: str, arguments: dict[str, Any]) -> mcp_types.CallToolResult:
        """Run one tool, reconnecting once if the session had broken."""
        client = self._client
        try:
            return await self._connected().call_tool(name, arguments)
        except MCPError:
            raise
        except Exception:
            logger.warning("Tool server connection broke; reconnecting", extra={"server": self.name})
            await self._reconnect(client)
            return await self._connected().call_tool(name, arguments)

    async def _reconnect(self, broken: Client | None) -> None:
        async with self._reconnecting:
            # Another call may have reconnected while this one waited.
            if self._client is not broken and self._client is not None:
                return
            await self.close()
            await self.open()

    def _connected(self) -> Client:
        if self._client is None:
            raise ToolServerUnavailable(f"{self.name} is not connected")
        return self._client

    async def _hold_session(self) -> None:
        try:
            async with AsyncExitStack() as stack:
                self._client = await self._connect(stack)
                self._ready.set()
                await self._stop.wait()
        except Exception as exc:
            self._failure = exc
            logger.warning("Tool server session ended", extra={"server": self.name, "error": repr(exc)})
        finally:
            self._client = None
            self._ready.set()


class InProcessConnection(ToolServerConnection):
    """A server running in this process, reached without a network or a framing."""

    def __init__(self, server: Server[Any]) -> None:
        super().__init__(server.name)
        self._server = server

    async def _connect(self, stack: AsyncExitStack) -> Client:
        return await stack.enter_async_context(Client(self._server, raise_exceptions=False))


class StreamableHttpConnection(ToolServerConnection):
    """A remote server over MCP's streamable HTTP transport."""

    def __init__(self, name: str, url: str, headers: dict[str, str]) -> None:
        super().__init__(name)
        self._url = url
        self._headers = headers

    async def _connect(self, stack: AsyncExitStack) -> Client:
        # The SDK's own defaults: a long read, because a server may hold a
        # response stream open, and short everything else.
        http = await stack.enter_async_context(
            httpx2.AsyncClient(headers=self._headers, timeout=httpx2.Timeout(30.0, read=300.0))
        )
        transport = streamable_http_client(self._url, http_client=http)
        return await stack.enter_async_context(
            Client(transport, read_timeout_seconds=CALL_TIMEOUT_SECONDS)
        )
