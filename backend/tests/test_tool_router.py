"""
Many servers as one list of tools: naming, routing, policy, and what happens
when a server is not there.

The second server is a real MCP server in this process, so every call crosses
the same client and session a remote one would.
"""
from contextlib import AsyncExitStack
from typing import Any

import mcp_types
import pytest
from mcp import Client
from mcp.server import Server, ServerRequestContext

from app.services.tools.assembly import cv_tool_server
from app.services.tools.connection import (
    InProcessConnection,
    StreamableHttpConnection,
    ToolServerConnection,
    ToolServerUnavailable,
)
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolNameConflict, ToolRouter, ToolServer
from app.services.search import CVSearch


class EchoServer:
    """A stand-in remote: it says back what it was called with."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.server: Server[Any] = Server("echo", on_list_tools=self.list_tools, on_call_tool=self.call_tool)

    async def list_tools(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.PaginatedRequestParams | None
    ) -> mcp_types.ListToolsResult:
        schema = {"type": "object", "properties": {"owner": {"type": "string"}}}
        return mcp_types.ListToolsResult(
            tools=[
                mcp_types.Tool(name="get_file_contents", description="Read a file.", input_schema=schema),
                mcp_types.Tool(name="delete_repository", description="Gone.", input_schema=schema),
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
            allowed_tools=frozenset({"get_file_contents"}),
            allowed_arguments={"owner": frozenset({"octo-owner"})},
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
    assert names == ["search_entry_index", "read_entry_full", "echo_get_file_contents"]


async def test_a_tool_the_policy_does_not_list_is_never_offered(router, echo):
    assert router.describe("echo_delete_repository") is None
    outcome = await router.call_tool("echo_delete_repository", {"owner": "octo-owner"})
    assert outcome.is_error
    assert echo.calls == []


async def test_a_server_s_instructions_ride_on_its_tools(router):
    description = router.describe("echo_get_file_contents")
    assert description is not None
    assert description.description.endswith("Only The owner's repositories.")
    assert description.progress_code == "code_lookup"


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


async def test_two_servers_may_not_offer_one_name(corpus, echo):
    router = ToolRouter()
    with pytest.raises(ToolNameConflict):
        await router.start([echo_server(echo), echo_server(EchoServer())])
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
        await connection.close()
        outcome = await router.call_tool("echo_get_file_contents", {"owner": "octo-owner"})
        assert not outcome.is_error
    finally:
        await router.close()
