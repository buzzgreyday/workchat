"""
The tool servers this application runs with, put together.

The one place that knows which servers exist: the CV, always, and whatever the
tool-server file switches on — in-process servers from the registry in
`in_process.py`, remote ones by URL. The router does not know the CV is
special, and the CV server does not know it is being routed.
"""

from app.services.search import CVSearch
from app.services.tools import cv_entries
from app.services.tools.config import InProcessServerConfig, RemoteServerConfig, ToolServersConfig
from app.services.tools.connection import InProcessConnection, StreamableHttpConnection
from app.services.tools.in_process import IN_PROCESS_SERVERS
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolRouter, ToolServer


def cv_tool_server(search: CVSearch) -> ToolServer:
    """
    The CV's tools, required and unprefixed, with how to use them.

    Required, because a chat that cannot read the CV has nothing to say.
    Unprefixed, because they are the chat's own and the names the evals use.
    """
    return ToolServer(
        connection=InProcessConnection(cv_entries.CVEntriesServer(search).server),
        policy=ToolPolicy(),
        progress_code=cv_entries.PROGRESS_CODE,
        instructions=cv_entries.INSTRUCTIONS,
        required=True,
    )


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


async def open_tool_router(search: CVSearch, servers: ToolServersConfig = ToolServersConfig()) -> ToolRouter:
    """A started router over the CV and every optional server switched on; the CV alone by default."""
    router = ToolRouter()
    await router.start(
        [
            cv_tool_server(search),
            *(in_process_tool_server(config) for config in servers.in_process),
            *(remote_tool_server(config) for config in servers.remote),
        ]
    )
    return router
