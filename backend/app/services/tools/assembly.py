"""
The tool servers this application runs with, put together.

The one place that knows which servers exist: those the caller built — the
CV's, when the knowledge mode has any (`services/knowledge`) — and whatever the
tool-server file switches on: in-process servers from the registry in
`in_process.py`, remote ones by URL. Nothing here knows what the CV is: the
retrieval mode hands its server in like any other, and the full-context mode
hands in none.
"""

from collections.abc import Sequence

from app.services.tools.config import InProcessServerConfig, RemoteServerConfig, ToolServersConfig
from app.services.tools.connection import InProcessConnection, StreamableHttpConnection
from app.services.tools.in_process import IN_PROCESS_SERVERS
from app.services.tools.router import ToolRouter, ToolServer


def in_process_tool_server(config: InProcessServerConfig) -> ToolServer:
    """An optional server from this process, prefixed with its name."""
    return ToolServer(
        connection=InProcessConnection(
            IN_PROCESS_SERVERS[config.name].server_from(config.options), config.connection
        ),
        policy=config.policy,
        progress_code=config.progress_code,
        instructions=config.instructions,
        prefix=f"{config.name}_",
        result_notes=config.result_notes,
    )


def remote_tool_server(config: RemoteServerConfig) -> ToolServer:
    """A server from the tool-server file, prefixed with its name."""
    return ToolServer(
        connection=StreamableHttpConnection(config.name, config.url, dict(config.headers), config.connection),
        policy=config.policy,
        progress_code=config.progress_code,
        instructions=config.instructions,
        prefix=f"{config.name}_",
        result_notes=config.result_notes,
    )


async def open_tool_router(
    servers: Sequence[ToolServer], configured: ToolServersConfig = ToolServersConfig()
) -> ToolRouter:
    """
    A started router over `servers`, then every optional server switched on.

    `servers` first, so their tools lead the list the model sees. It may be
    empty — the full-context mode has no tools of its own — and a router with
    nothing in it is a chat whose model is offered no tools.
    """
    router = ToolRouter()
    await router.start(
        [
            *servers,
            *(in_process_tool_server(config) for config in configured.in_process),
            *(remote_tool_server(config) for config in configured.remote),
        ]
    )
    return router
