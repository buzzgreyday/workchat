"""
Many tool servers, offered to the chat as one list of tools.

The router decides three things and nothing else: what each tool is called in
public, which server answers a name, and which policy a call is held to on the
way. It does not know what any tool does, and it never raises from a call —
whatever goes wrong becomes text the model can read and act on, because the
alternative is a turn that dies on a mistake the model could have corrected.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import mcp_types
from mcp.shared.exceptions import MCPError

from app.common.logging.logging import logger
from app.services.tools.connection import ToolServerConnection, ToolServerUnavailable
from app.services.tools.policy import PolicyViolation, ToolPolicy
from app.services.tools.provider import ToolDescription, ToolOutcome

# What OpenAI accepts as a function name. A server's own names are checked
# against it once, at startup, rather than refused by the model on every call.
_PUBLIC_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class ToolNameConflict(ValueError):
    """Two tools would be offered under one name, or one name is unusable."""


@dataclass(frozen=True, slots=True)
class ToolServer:
    """
    A server, and how this application offers its tools.

    `prefix` goes in front of each tool's name, so two servers can both have a
    `search` and the model can tell whose is whose. `required` says whether the
    application can serve without it: the CV can't, GitHub can.
    """

    connection: ToolServerConnection
    policy: ToolPolicy
    progress_code: str
    instructions: str = ""
    prefix: str = ""
    required: bool = False


@dataclass(frozen=True, slots=True)
class _Route:
    server: ToolServer
    remote_name: str
    description: ToolDescription


class ToolRouter:
    """Implements ToolProvider over any number of MCP servers."""

    def __init__(self) -> None:
        self._routes: dict[str, _Route] = {}
        self._started: list[ToolServer] = []

    async def start(self, servers: Sequence[ToolServer]) -> None:
        """
        Connect each server and learn its tools.

        A required server that fails stops startup. Any other is logged and
        left out, so a remote outage costs the chat a capability, not its life.
        """
        for server in servers:
            try:
                await server.connection.open()
                tools = await server.connection.list_tools()
            except ToolServerUnavailable as exc:
                if server.required:
                    await server.connection.close()
                    await self.close()
                    raise
                logger.warning("Tool server left out", extra={"server": server.connection.name, "error": str(exc)})
                await server.connection.close()
                continue
            self._started.append(server)
            for tool in tools:
                if server.policy.permits_tool(tool.name):
                    self._add_route(server, tool)
            logger.info(
                "Tool server connected",
                extra={"server": server.connection.name, "tools": self.names_from(server)},
            )

    async def close(self) -> None:
        for server in self._started:
            await server.connection.close()
        self._started.clear()
        self._routes.clear()

    def list_tools(self) -> list[ToolDescription]:
        return [route.description for route in self._routes.values()]

    def describe(self, name: str) -> ToolDescription | None:
        route = self._routes.get(name)
        return route.description if route else None

    def names_from(self, server: ToolServer) -> list[str]:
        return [name for name, route in self._routes.items() if route.server is server]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        route = self._routes.get(name)
        if route is None:
            return ToolOutcome(f"Unknown tool: {name}", is_error=True)
        policy = route.server.policy
        try:
            checked = policy.check(arguments)
            result = await route.server.connection.call(route.remote_name, checked)
        except PolicyViolation as refusal:
            logger.info("Tool call refused by policy", extra={"tool": name})
            return ToolOutcome(f"Error: {refusal}", is_error=True)
        except MCPError as exc:
            logger.warning("Tool server answered with an error", extra={"tool": name, "error": str(exc)})
            return ToolOutcome(f"Error from '{name}': {exc}", is_error=True)
        except Exception:
            logger.exception("Tool failed", extra={"tool": name})
            return ToolOutcome(f"Tool '{name}' failed to execute.", is_error=True)
        return ToolOutcome(policy.trim(_flatten(result)), is_error=bool(result.is_error))

    def _add_route(self, server: ToolServer, tool: mcp_types.Tool) -> None:
        public_name = f"{server.prefix}{tool.name}"
        if not _PUBLIC_NAME.match(public_name):
            raise ToolNameConflict(f"'{public_name}' from {server.connection.name} is not a usable tool name")
        if public_name in self._routes:
            raise ToolNameConflict(f"'{public_name}' is offered by more than one server")
        description = tool.description or ""
        if server.instructions:
            description = f"{description}\n\n{server.instructions}".strip()
        self._routes[public_name] = _Route(
            server=server,
            remote_name=tool.name,
            description=ToolDescription(
                name=public_name,
                description=description,
                input_schema=dict(tool.input_schema),
                progress_code=server.progress_code,
            ),
        )


def _flatten(result: mcp_types.CallToolResult) -> str:
    """
    A result's content as one string.

    Text is what a model reads, so text is what it gets. Structured content
    without text is serialised; anything else — an image, audio — is named
    rather than dropped silently.
    """
    parts: list[str] = []
    for block in result.content:
        if isinstance(block, mcp_types.TextContent):
            parts.append(block.text)
        elif isinstance(block, mcp_types.EmbeddedResource) and isinstance(
            block.resource, mcp_types.TextResourceContents
        ):
            parts.append(block.resource.text)
        else:
            parts.append(f"[{block.type} content omitted]")
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, indent=2))
    return "\n".join(parts)
