"""
Many servers as one list of tools: naming, routing, policy, and what happens
when a server is not there.

The second server is a real MCP server in this process, so every call crosses
the same client and session a remote one would.
"""
import asyncio
import socket
import ssl
from contextlib import AsyncExitStack
from typing import Any

import httpx2
import mcp_types
import pytest
from mcp import Client
from mcp.server import Server, ServerRequestContext
from mcp.shared.exceptions import MCPError

from app.services.knowledge.rag import cv_tool_server
from app.services.tools.connection import (
    ConnectionSettings,
    InProcessConnection,
    StreamableHttpConnection,
    ToolServerConnection,
    ToolServerUnavailable,
)
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolNameConflict, ToolRouter, ToolServer
from app.services.knowledge.rag import CVSearch


class EchoServer:
    """A stand-in remote: it says back what it was called with."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.server: Server[Any] = Server("echo", on_list_tools=self.list_tools, on_call_tool=self.call_tool)

    async def list_tools(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.PaginatedRequestParams | None
    ) -> mcp_types.ListToolsResult:
        by_owner = {"type": "object", "properties": {"owner": {"type": "string"}}}
        by_query = {"type": "object", "properties": {"query": {"type": "string"}}}
        unguarded = {"type": "object", "properties": {"q": {"type": "string"}}}
        return mcp_types.ListToolsResult(
            tools=[
                mcp_types.Tool(name="get_file_contents", description="Read a file.", input_schema=by_owner),
                mcp_types.Tool(name="search_code", description="Search code.", input_schema=by_query),
                mcp_types.Tool(name="search_everything", description="Search all.", input_schema=unguarded),
                mcp_types.Tool(name="delete_repository", description="Gone.", input_schema=by_owner),
            ]
        )

    async def call_tool(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult:
        self.calls.append((params.name, dict(params.arguments or {})))
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=f"contents of {params.arguments}")]
        )


class UnreachableConnection(ToolServerConnection):
    """A server that is never there."""

    async def _connect(self, stack: AsyncExitStack) -> Client:
        raise ConnectionRefusedError("nobody home")


class HangingConnection(ToolServerConnection):
    """A server that takes the connection and never answers the handshake."""

    async def _connect(self, stack: AsyncExitStack) -> Client:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class RefusesToListConnection(InProcessConnection):
    """Connects, then answers tools/list with a JSON-RPC error."""

    sessions_ended = 0

    async def list_tools(self) -> list[mcp_types.Tool]:
        raise MCPError(code=-32000, message="rate limited")

    async def end_session(self, grace_seconds: float = 5.0) -> None:
        self.sessions_ended += 1
        await super().end_session(grace_seconds)


class ComesBackLater(InProcessConnection):
    """Unreachable for its first `down_for` attempts, then an ordinary server."""

    def __init__(self, server, down_for: int, settings: ConnectionSettings | None = None) -> None:
        super().__init__(server, settings or ConnectionSettings(retry_seconds=0.05))
        self.down_for = down_for
        self.attempts = 0

    async def _connect(self, stack: AsyncExitStack) -> Client:
        self.attempts += 1
        if self.attempts <= self.down_for:
            raise ConnectionRefusedError("not yet")
        return await super()._connect(stack)


class DiesAfterFirstConnection(InProcessConnection):
    """Connects once; every reconnect after that is refused."""

    attempts = 0

    async def _connect(self, stack: AsyncExitStack) -> Client:
        self.attempts += 1
        if self.attempts > 1:
            raise ConnectionRefusedError("down")
        return await super()._connect(stack)


@pytest.fixture
def corpus(tmp_path):
    (tmp_path / "iedi.md").write_text(
        "---\ntitle: iEDI\ntype: experience\ntags: [python]\nsummary: Backend.\n---\nA monolith.\n"
    )
    return CVSearch(resources_dir=tmp_path)


@pytest.fixture
def echo():
    return EchoServer()


def echo_server(echo: EchoServer, **overrides: Any) -> ToolServer:
    options: dict[str, Any] = {
        "connection": InProcessConnection(echo.server),
        "policy": ToolPolicy(
            allowed_tools=frozenset({"get_file_contents", "search_code", "search_everything"}),
            allowed_arguments={"owner": frozenset({"octo-owner"})},
            search_owners=("octo-owner",),
            max_result_chars=200,
        ),
        "progress_code": "code_lookup",
        "instructions": "Only The owner's repositories.",
        "prefix": "echo_",
        **overrides,
    }
    return ToolServer(**options)


@pytest.fixture
async def router(corpus, echo):
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(echo)])
    try:
        yield router
    finally:
        await router.close()


async def test_a_remote_tool_is_prefixed_and_the_cv_s_are_not(router):
    names = [tool.name for tool in router.list_tools()]
    assert names == ["search_entry_index", "read_entry_full", "echo_get_file_contents", "echo_search_code"]


async def test_a_tool_the_policy_does_not_list_is_never_offered(router, echo):
    assert router.describe("echo_delete_repository") is None
    outcome = await router.call_tool("echo_delete_repository", {"owner": "octo-owner"})
    assert outcome.is_error
    assert echo.calls == []


async def test_a_server_s_instructions_are_sent_once_not_per_tool(router):
    """Every description goes with every model call; seven copies cost seven times."""
    first = router.describe("echo_get_file_contents")
    second = router.describe("echo_search_code")
    assert first is not None and second is not None
    assert "Only The owner's repositories." in first.description
    assert "echo_search_code" in first.description
    assert "Only The owner's repositories." not in second.description
    assert second.progress_code == "code_lookup"


async def test_a_tool_the_policy_could_not_check_is_not_offered(router):
    """Its query is called `q`, so the owner limit would never see it."""
    assert router.describe("echo_search_everything") is None


async def test_a_call_reaches_its_server_under_the_server_s_own_name(router, echo):
    outcome = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
    assert not outcome.is_error
    assert echo.calls == [("get_file_contents", {"owner": "octo-owner"})]


async def test_a_refused_call_never_leaves_the_process(router, echo):
    outcome = await router.call_tool("echo_get_file_contents", {"owner": "someone-else"})
    assert outcome.is_error
    assert "octo-owner" in outcome.text
    assert echo.calls == []


async def test_an_unknown_tool_is_named(router):
    outcome = await router.call_tool("teleport", {})
    assert outcome == type(outcome)("Unknown tool: teleport", is_error=True)


async def test_a_remote_that_will_not_connect_is_left_out(corpus):
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=UnreachableConnection("gone"))])
    try:
        assert [tool.name for tool in router.list_tools()] == ["search_entry_index", "read_entry_full"]
    finally:
        await router.close()


async def test_a_server_being_retried_has_its_prefix_reported_as_pending(corpus):
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=UnreachableConnection("gone"))])
    try:
        assert router.pending_prefixes() == ["echo_"]
    finally:
        await router.close()


async def test_a_remote_over_http_that_is_not_listening_is_left_out(corpus):
    """The real transport, against a port nothing listens on."""
    unreachable = StreamableHttpConnection("github", "http://127.0.0.1:9/mcp", {})
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=unreachable)])
    try:
        assert router.describe("echo_get_file_contents") is None
    finally:
        await router.close()


async def test_a_required_server_that_will_not_connect_stops_startup(echo):
    router = ToolRouter()
    with pytest.raises(ToolServerUnavailable):
        await router.start([echo_server(echo), echo_server(EchoServer(), connection=UnreachableConnection("cv"), required=True, prefix="cv_")])
    assert router.list_tools() == []


async def test_a_server_whose_names_are_taken_is_left_out(echo):
    router = ToolRouter()
    await router.start([echo_server(echo), echo_server(EchoServer())])
    try:
        assert len(router.list_tools()) == 2
    finally:
        await router.close()


async def test_a_required_server_whose_names_are_taken_stops_startup(echo):
    router = ToolRouter()
    with pytest.raises(ToolNameConflict):
        await router.start([echo_server(echo), echo_server(EchoServer(), required=True)])
    assert router.list_tools() == []


async def test_a_remote_whose_tool_list_fails_is_left_out_and_its_session_ended(corpus):
    """It connected, then answered tools/list with an error — a rate limit, say."""
    refusing = RefusesToListConnection(EchoServer().server)
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=refusing)])
    try:
        assert [tool.name for tool in router.list_tools()] == ["search_entry_index", "read_entry_full"]
        assert refusing.sessions_ended == 1
    finally:
        await router.close()


async def test_a_server_left_out_at_startup_is_let_in_when_it_comes_back(corpus):
    """A blip during a deploy should cost a minute of GitHub, not GitHub until the next restart."""
    late = ComesBackLater(EchoServer().server, down_for=2)
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=late)])
    try:
        revision = router.revision
        assert router.describe("echo_get_file_contents") is None
        async with asyncio.timeout(2):
            while router.describe("echo_get_file_contents") is None:
                await asyncio.sleep(0.02)
        assert late.attempts == 3
        assert router.revision > revision
    finally:
        await router.close()


async def test_the_model_is_offered_a_server_that_came_back(corpus):
    from app.services.chat.model_tools import ModelTools

    late = ComesBackLater(EchoServer().server, down_for=1)
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=late)])
    try:
        tools = ModelTools(router)
        assert "echo_get_file_contents" not in [s["function"]["name"] for s in tools.schemas()]
        async with asyncio.timeout(2):
            while router.describe("echo_get_file_contents") is None:
                await asyncio.sleep(0.02)
        assert "echo_get_file_contents" in [s["function"]["name"] for s in tools.schemas()]
    finally:
        await router.close()


async def test_closing_stops_the_retries(corpus):
    never = ComesBackLater(EchoServer().server, down_for=10_000)
    router = ToolRouter()
    await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=never)])
    await asyncio.sleep(0.15)
    await router.close()
    attempts = never.attempts
    await asyncio.sleep(0.15)
    assert never.attempts == attempts


async def test_a_handshake_that_hangs_gives_up_on_time(corpus):
    """Closing must cancel a session still inside its handshake, not wait on it."""
    hanging = HangingConnection("slow", ConnectionSettings(connect_timeout_seconds=0.2))
    router = ToolRouter()
    async with asyncio.timeout(2):
        await router.start([cv_tool_server(corpus), echo_server(EchoServer(), connection=hanging)])
    try:
        assert router.describe("echo_get_file_contents") is None
    finally:
        await router.close()


async def test_a_server_that_stays_down_is_not_retried_by_every_call(echo):
    connection = DiesAfterFirstConnection(echo.server)
    router = ToolRouter()
    await router.start([echo_server(echo, connection=connection)])
    try:
        await connection.end_session()  # as if the remote dropped
        first = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
        second = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
        assert "unavailable" in first.text and "unavailable" in second.text
        assert connection.attempts == 2  # the start, and one reconnect: the second call never tried
    finally:
        await router.close()


async def test_a_long_result_is_trimmed_by_the_server_s_policy(corpus, echo):
    router = ToolRouter()
    tight = echo_server(echo, policy=ToolPolicy(max_result_chars=5))
    await router.start([tight])
    try:
        outcome = await router.call_tool("echo_get_file_contents", {"owner": "anyone"})
        assert "[Truncated" in outcome.text
    finally:
        await router.close()


async def test_a_broken_session_is_reopened_for_the_next_call(echo):
    connection = InProcessConnection(echo.server)
    router = ToolRouter()
    await router.start([echo_server(echo, connection=connection)])
    try:
        # As if the remote dropped: the session task is gone.
        await connection.end_session()
        outcome = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
        assert not outcome.is_error
    finally:
        await router.close()


def test_only_a_broken_connection_counts_as_one():
    """A reply that failed validation is the server up, not the session down."""
    from mcp import ConnectionClosedError

    from app.services.tools.connection import is_broken_connection

    assert is_broken_connection(ConnectionClosedError(code=-1, message="closed"))
    assert is_broken_connection(ExceptionGroup("wrapped", [ConnectionRefusedError()]))
    assert not is_broken_connection(ValueError("bad reply"))
    # One slow answer is one call's failure; ending the shared session for it
    # would cancel every other hirer's call on it.
    assert not is_broken_connection(TimeoutError())
    assert not is_broken_connection(httpx2.ReadTimeout("slow"))
    assert is_broken_connection(httpx2.ConnectError("refused"))


@pytest.mark.parametrize(
    "exc",
    [
        httpx2.ConnectTimeout("dark"),        # unreachable: mark it down, don't make every call wait
        httpx2.PoolTimeout("dark"),
        httpx2.ReadError("server restarted"),  # the stream died mid-call
        httpx2.WriteError("reset"),
        socket.gaierror("dns"),                # an OSError, not a ConnectionError
        ssl.SSLError("tls"),
        ExceptionGroup("wrapped", [httpx2.ReadError("x")]),
    ],
)
def test_a_dead_or_unreachable_transport_is_a_broken_connection(exc):
    from app.services.tools.connection import is_broken_connection

    assert is_broken_connection(exc)


@pytest.mark.parametrize("exc", [httpx2.ReadTimeout("slow"), httpx2.WriteTimeout("slow"), TimeoutError()])
def test_a_slow_answer_is_one_call_s_failure(exc):
    from app.services.tools.connection import is_broken_connection

    assert not is_broken_connection(exc)
    assert not is_broken_connection(MCPError(code=-32000, message="rate limited"))


async def test_an_omitted_owner_is_refused_through_the_router(router, echo):
    """The tool takes `owner`, so leaving it out is not a way past the limit."""
    outcome = await router.call_tool("echo_get_file_contents", {})
    assert outcome.is_error
    assert "'owner' is required" in outcome.text
    assert echo.calls == []


async def test_a_call_after_shutdown_does_not_reopen_the_server(echo):
    """A turn still running as the application stops must not leave a new session behind."""
    connection = DiesAfterFirstConnection(echo.server)
    router = ToolRouter()
    await router.start([echo_server(echo, connection=connection)])
    await router.close()
    # A call already in flight holds the connection itself, not the router's route.
    with pytest.raises(ToolServerUnavailable):
        await connection.call("get_file_contents", {"owner": "octo-owner"})
    with pytest.raises(ToolServerUnavailable, match="closed"):
        await connection.open()
    assert connection.attempts == 1



class SlowServer(EchoServer):
    """Answers, eventually."""

    async def call_tool(self, ctx, params):
        await asyncio.sleep(5)
        return await super().call_tool(ctx, params)


async def test_an_in_process_call_is_held_to_the_call_timeout():
    """The limit is the hirer's patience, and that does not depend on where the server runs."""
    slow = SlowServer()
    connection = InProcessConnection(slow.server, ConnectionSettings(call_timeout_seconds=0.2))
    router = ToolRouter()
    await router.start([echo_server(slow, connection=connection)])
    try:
        async with asyncio.timeout(2):
            outcome = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
        assert outcome.is_error
    finally:
        await router.close()



async def test_each_waiting_server_keeps_its_own_schedule_and_backs_off(corpus):
    """A slow-to-retry server is not pulled along by a quick one, and neither is asked for ever at one pace."""
    quick = ComesBackLater(EchoServer().server, down_for=10_000,
                           settings=ConnectionSettings(retry_seconds=0.05, retry_max_seconds=10))
    patient = ComesBackLater(EchoServer().server, down_for=10_000,
                             settings=ConnectionSettings(retry_seconds=5, retry_max_seconds=10))
    router = ToolRouter()
    await router.start([
        cv_tool_server(corpus),
        echo_server(EchoServer(), connection=quick),
        echo_server(EchoServer(), connection=patient, prefix="patient_"),
    ])
    try:
        await asyncio.sleep(0.5)
    finally:
        await router.close()
    assert patient.attempts == 1  # startup only: its 5 s have not come round
    # Retries after 0.05, then 0.1, 0.2 more: backing off, not ten at a flat 0.05.
    assert 3 <= quick.attempts <= 5


class FailingEcho(EchoServer):
    """Answers every call with a tool error."""

    async def call_tool(self, ctx, params):
        return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text="no such file")], is_error=True)


async def test_a_result_note_follows_the_tool_s_result(echo):
    """Read right after the result, where a model weighs it most."""
    router = ToolRouter()
    await router.start([echo_server(echo, result_notes={"get_file_contents": "Quote the code."})])
    try:
        outcome = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
    finally:
        await router.close()
    assert outcome.text.endswith("\n\nQuote the code.")


async def test_a_result_note_survives_trimming():
    """A long file must not cut off the note that says what to do with it."""
    router = ToolRouter()
    tight = echo_server(EchoServer(), policy=ToolPolicy(max_result_chars=5), result_notes={"get_file_contents": "NOTE"})
    await router.start([tight])
    try:
        outcome = await router.call_tool("echo_get_file_contents", {"owner": "anyone"})
    finally:
        await router.close()
    assert "[Truncated" in outcome.text
    assert outcome.text.endswith("NOTE")


async def test_an_error_result_carries_no_note():
    router = ToolRouter()
    await router.start([echo_server(FailingEcho(), result_notes={"get_file_contents": "Quote the code."})])
    try:
        outcome = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
    finally:
        await router.close()
    assert outcome.is_error
    assert "Quote the code." not in outcome.text


async def test_a_note_for_a_tool_the_server_does_not_offer_is_warned_about(echo, caplog):
    router = ToolRouter()
    await router.start([echo_server(echo, result_notes={"get_file_contnets": "typo"})])
    await router.close()
    assert "Result notes for tools this server does not offer" in caplog.text
