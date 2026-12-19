"""
The tool servers this application runs with, put together.

The one place that knows which servers exist: the CV, always, and whatever the
tool-server file declares. The router does not know the CV is special, and the
CV server does not know it is being routed.
"""

from collections.abc import Sequence

from app.services.search import CVSearch
from app.services.tools import cv_entries
from app.services.tools.config import ToolServerConfig
from app.services.tools.connection import InProcessConnection, StreamableHttpConnection
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolRouter, ToolServer


def cv_tool_server(search: CVSearch) -> ToolServer:
    """
    The CV's tools, required and unprefixed.

    Required, because a chat that cannot read the CV has nothing to say.
    Unprefixed, because they are the chat's own and the names the system
    prompt and the evals use.
    """
    return ToolServer(
        connection=InProcessConnection(cv_entries.CVEntriesServer(search).server),
        policy=ToolPolicy(),
        progress_code=cv_entries.PROGRESS_CODE,
        required=True,
    )


def remote_tool_server(config: ToolServerConfig) -> ToolServer:
    """A server from the tool-server file, prefixed with its name."""
    return ToolServer(
        connection=StreamableHttpConnection(config.name, config.url, dict(config.headers)),
        policy=config.policy,
        progress_code=config.progress_code,
        instructions=config.instructions,
        prefix=f"{config.name}_",
    )


async def open_tool_router(search: CVSearch, remote: Sequence[ToolServerConfig]) -> ToolRouter:
    """A started router over the CV and every configured remote server."""
    router = ToolRouter()
    await router.start([cv_tool_server(search), *(remote_tool_server(config) for config in remote)])
    return router
