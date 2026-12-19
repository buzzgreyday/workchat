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
session. Only a broken connection does that — a closed stream, a refused socket,
a dead session. A call the server answered with an error, or a reply that did
not validate, is the server being up and saying something this call could not
use: tearing the session down would cancel every other hirer's call on it, and
asking again would get the same answer.

A reconnect that fails marks the server down for `retry_seconds`. Calls in
that window fail at once rather than each waiting out a connect timeout of its
own, which is what a hirer would otherwise sit through, once per tool, while
GitHub is down.
"""

import asyncio
import time
from abc import ABC, abstractmethod
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

import anyio
import httpx2
import mcp_types
from mcp import Client, ConnectionClosedError
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server

from app.common.logging.logging import logger

# How long a session that was asked to stop gets to say goodbye — a DELETE to
# end an HTTP session — before it is cancelled. Shutdown's business, not a
# server's, so not configured per server.
CLOSE_GRACE_SECONDS = 5.0


@dataclass(frozen=True, slots=True)
class ConnectionSettings:
    """
    How patient to be with one server. Each can be set per server, under
    `connection` in its `tool-servers.json` entry; these are the defaults.

    `connect_timeout_seconds`: how long the handshake may take before the
    server is left out. `call_timeout_seconds`: how long one tool call may take
    — a hirer is watching a progress line while it runs, so it is seconds, and
    it applies in-process as much as over the network. `retry_seconds`: how
    long a server that could not be reached is left alone before it is tried
    again, whether it dropped mid-life or was never there at startup.
    `retry_max_seconds`: how far a server still unreachable at startup backs
    off — each failed retry doubles the wait, up to this.
    """

    connect_timeout_seconds: float = 15.0
    call_timeout_seconds: float = 30.0
    retry_seconds: float = 30.0
    retry_max_seconds: float = 600.0

# How a failure is read, in three kinds. The session is shared by every hirer's
# calls, so ending it costs all of them theirs — but keeping a dead one costs
# every later call, so the line between them matters both ways.
#
# Unreachable: the server could not be reached at all. The connection is broken,
# and a failed reconnect marks it down, so later calls fail at once.
_UNREACHABLE: tuple[type[BaseException], ...] = (httpx2.ConnectTimeout, httpx2.PoolTimeout)
# Slow: the server was reached and did not answer in time. One call failed; the
# session is fine. Checked after `_UNREACHABLE`, whose timeouts are also these.
_SLOW: tuple[type[BaseException], ...] = (TimeoutError, httpx2.TimeoutException)
# Broken: anything else that says the transport itself failed — a closed stream,
# a reset, a read or write error, DNS, TLS. OSError covers the socket-level ones
# (gaierror and SSLError are OSErrors but not ConnectionErrors).
_BROKEN_CONNECTION: tuple[type[BaseException], ...] = (
    ConnectionClosedError,
    anyio.ClosedResourceError,
    anyio.BrokenResourceError,
    anyio.EndOfStream,
    httpx2.TransportError,
    OSError,
)


class ToolServerUnavailable(Exception):
    """The server could not be reached, or stopped being reachable."""


def is_broken_connection(exc: BaseException) -> bool:
    """
    Whether `exc` says the connection broke, looking inside exception groups —
    the SDK's task groups wrap a transport's error in one.
    """
    if isinstance(exc, _UNREACHABLE):
        return True
    if isinstance(exc, _SLOW):
        return False
    if isinstance(exc, (ToolServerUnavailable, *_BROKEN_CONNECTION)):
        return True
    if isinstance(exc, BaseExceptionGroup):
        return any(is_broken_connection(inner) for inner in exc.exceptions)
    return False


class ToolServerConnection(ABC):
    """A session with one server. Subclasses say how it is reached."""

    def __init__(self, name: str, settings: ConnectionSettings | None = None) -> None:
        self.name = name
        self.settings = settings or ConnectionSettings()
        self._client: Client | None = None
        self._failure: BaseException | None = None
        self._ready = asyncio.Event()
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._reconnecting = asyncio.Lock()
        # time.monotonic() before which a reconnect is not attempted.
        self._down_until = 0.0
        # Set by close(), for good: a call still running when the application
        # shuts down must not reconnect a session nothing will ever close.
        self._closed = False

    @abstractmethod
    async def _connect(self, stack: AsyncExitStack) -> Client:
        """Enter a connected client on `stack`, which outlives the session."""

    async def open(self) -> None:
        """Connect, or raise ToolServerUnavailable saying why not."""
        if self._closed:
            raise ToolServerUnavailable(f"{self.name} is closed")
        self._ready, self._stop, self._failure = asyncio.Event(), asyncio.Event(), None
        self._task = asyncio.create_task(self._hold_session(), name=f"tool-server:{self.name}")
        try:
            async with asyncio.timeout(self.settings.connect_timeout_seconds):
                await self._ready.wait()
        except TimeoutError:
            await self.end_session(grace_seconds=0)
            raise ToolServerUnavailable(
                f"{self.name} did not answer within {self.settings.connect_timeout_seconds:g}s"
            )
        if self._client is None:
            raise ToolServerUnavailable(f"{self.name} could not be reached: {self._failure!r}")

    async def close(self, grace_seconds: float = CLOSE_GRACE_SECONDS) -> None:
        """End the session and never open another: the application is stopping."""
        self._closed = True
        await self.end_session(grace_seconds)

    async def end_session(self, grace_seconds: float = CLOSE_GRACE_SECONDS) -> None:
        """
        End the current session, leaving the connection free to open another.

        Asked to stop, then cancelled if it has not.

        A session still inside its handshake never reaches the point where it
        waits to be told to stop, so asking alone would leave `close` waiting on
        whatever timeout the transport has — minutes, for an HTTP read.
        """
        self._stop.set()
        task, self._task = self._task, None
        if task is None:
            return
        if self._client is None:
            task.cancel()
        _, pending = await asyncio.wait([task], timeout=grace_seconds)
        for unfinished in pending:
            unfinished.cancel()
        await asyncio.gather(task, return_exceptions=True)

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
        self._refuse_while_down()
        client = self._client
        try:
            return await self._connected().call_tool(name, arguments)
        except Exception as exc:
            if not is_broken_connection(exc):
                raise
            logger.warning("Tool server connection broke; reconnecting", extra={"server": self.name})
        await self._reconnect(client)
        return await self._connected().call_tool(name, arguments)

    async def _reconnect(self, broken: Client | None) -> None:
        async with self._reconnecting:
            # Another call may have reconnected, or failed to, while this one
            # waited for the lock. Either way there is nothing left to try.
            if self._client is not broken and self._client is not None:
                return
            self._refuse_while_down()
            await self.end_session()
            try:
                await self.open()
            except ToolServerUnavailable:
                self._down_until = time.monotonic() + self.settings.retry_seconds
                raise

    def _refuse_while_down(self) -> None:
        if time.monotonic() < self._down_until:
            raise ToolServerUnavailable(f"{self.name} is unavailable; it will be tried again shortly")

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

    def __init__(self, server: Server[Any], settings: ConnectionSettings | None = None) -> None:
        super().__init__(server.name, settings)
        self._server = server

    async def _connect(self, stack: AsyncExitStack) -> Client:
        return await stack.enter_async_context(
            Client(self._server, raise_exceptions=False, read_timeout_seconds=self.settings.call_timeout_seconds)
        )


class StreamableHttpConnection(ToolServerConnection):
    """A remote server over MCP's streamable HTTP transport."""

    def __init__(
        self, name: str, url: str, headers: dict[str, str], settings: ConnectionSettings | None = None
    ) -> None:
        super().__init__(name, settings)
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
            Client(transport, read_timeout_seconds=self.settings.call_timeout_seconds)
        )
