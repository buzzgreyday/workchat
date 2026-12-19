"""
Many tool servers, offered to the chat as one list of tools.

The router decides three things and nothing else: what each tool is called in
public, which server answers a name, and which policy a call is held to on the
way. It does not know what any tool does, and it never raises from a call —
whatever goes wrong becomes text the model can read and act on, because the
alternative is a turn that dies on a mistake the model could have corrected.
"""

import asyncio
import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import mcp_types
from mcp.shared.exceptions import MCPError

from app.common.logging.logging import logger
from app.services.tools.connection import ToolServerConnection, ToolServerUnavailable
from app.services.tools.policy import PolicyViolation, ToolPolicy, accepted_arguments
from app.services.tools.provider import ToolDescription, ToolOutcome

# What OpenAI accepts as a function name. A server's own names are checked
# against it once, at startup, rather than refused by the model on every call.
_PUBLIC_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class ToolNameConflict(ValueError):
    """Two servers would offer a tool under one name."""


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
    # A note appended to a tool's successful results, by the tool's own name.
    # Read right after the result, where a model weighs it most — the CV
    # search's `note` is the same idea, and the reason it works.
    result_notes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Route:
    server: ToolServer
    remote_name: str
    description: ToolDescription
    result_note: str | None
    # The argument names the tool's schema declares, which the policy needs to
    # tell an omitted argument from one the tool does not take.
    accepted: frozenset[str]


@dataclass(slots=True)
class _Retry:
    """One left-out server's retry schedule: when it is next due, and the wait after that."""

    server: ToolServer
    due: float
    delay: float

    @classmethod
    def first(cls, server: ToolServer) -> "_Retry":
        delay = server.connection.settings.retry_seconds
        return cls(server=server, due=time.monotonic() + delay, delay=delay)

    def back_off(self) -> None:
        self.delay = min(self.delay * 2, self.server.connection.settings.retry_max_seconds)
        self.due = time.monotonic() + self.delay


class ToolRouter:
    """Implements ToolProvider over any number of MCP servers."""

    def __init__(self) -> None:
        self._routes: dict[str, _Route] = {}
        self._started: list[ToolServer] = []
        # Optional servers that could not be reached at startup, each with its
        # own retry schedule, tried again in the background until it is in.
        self._waiting: list[_Retry] = []
        self._retrying: asyncio.Task[None] | None = None
        # Goes up whenever the list of tools changes, so whoever caches it —
        # the schemas sent to the model — knows to build it again.
        self.revision = 0

    async def start(self, servers: Sequence[ToolServer]) -> None:
        """
        Connect every server at once and learn their tools.

        At once, because startup should wait for the slowest server rather
        than the sum of them. A required server that fails, for any reason,
        stops startup and closes whatever else had connected. Any other is
        logged, left out, and tried again in the background every
        `retry_seconds`: a server that blinked during a deploy comes back on its
        own, as one that drops a minute later already does.

        Routes are admitted in the order the servers were given, so the list
        the model sees does not depend on which server answered first.
        """
        outcomes = await asyncio.gather(*(self._learn_routes(server) for server in servers), return_exceptions=True)
        try:
            for server, outcome in zip(servers, outcomes):
                if isinstance(outcome, BaseException):
                    self._leave_out(server, outcome)
                    self._waiting.append(_Retry.first(server))
                else:
                    await self._admit(server, outcome)
        except BaseException:
            await asyncio.gather(*(server.connection.close() for server in servers), return_exceptions=True)
            self._started.clear()
            self._waiting.clear()
            self._routes.clear()
            raise
        if self._waiting:
            self._retrying = asyncio.create_task(self._retry_waiting(), name="tool-router:retry")

    async def close(self) -> None:
        if self._retrying is not None:
            self._retrying.cancel()
            await asyncio.gather(self._retrying, return_exceptions=True)
            self._retrying = None
        servers = [*self._started, *(retry.server for retry in self._waiting)]
        await asyncio.gather(*(server.connection.close() for server in servers), return_exceptions=True)
        self._started.clear()
        self._waiting.clear()
        self._routes.clear()
        self.revision += 1

    def list_tools(self) -> list[ToolDescription]:
        return [route.description for route in self._routes.values()]

    def describe(self, name: str) -> ToolDescription | None:
        route = self._routes.get(name)
        return route.description if route else None

    def pending_prefixes(self) -> list[str]:
        """The name prefixes of servers still being retried: their tools are not known yet, not absent."""
        return [retry.server.prefix for retry in self._waiting if retry.server.prefix]

    def names_from(self, server: ToolServer) -> list[str]:
        return [name for name, route in self._routes.items() if route.server is server]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        route = self._routes.get(name)
        if route is None:
            return ToolOutcome(f"Unknown tool: {name}", is_error=True)
        policy = route.server.policy
        try:
            checked = policy.check(arguments, route.accepted)
            result = await route.server.connection.call(route.remote_name, checked)
            text = policy.trim(_flatten(result))
            if route.result_note and not result.is_error:
                # After trimming, so a long result cannot cut the note off.
                text = f"{text}\n\n{route.result_note}"
            return ToolOutcome(text, is_error=bool(result.is_error))
        except PolicyViolation as refusal:
            logger.info("Tool call refused by policy", extra={"tool": name})
            return ToolOutcome(f"Error: {refusal}", is_error=True)
        except ToolServerUnavailable:
            logger.warning("Tool server unavailable", extra={"tool": name})
            return ToolOutcome(
                f"Error: '{name}' is unavailable right now. Answer from what you already have, "
                "and say that this source could not be reached.",
                is_error=True,
            )
        except MCPError as exc:
            logger.warning("Tool server answered with an error", extra={"tool": name, "error": str(exc)})
            return ToolOutcome(f"Error from '{name}': {exc}", is_error=True)
        except Exception:
            logger.exception("Tool failed", extra={"tool": name})
            return ToolOutcome(f"Tool '{name}' failed to execute.", is_error=True)

    async def _learn_routes(self, server: ToolServer) -> list[_Route]:
        """
        Connect one server and work out its routes.

        On failure its session is ended but the connection is not closed, so a
        server left out can be tried again.
        """
        try:
            await server.connection.open()
            return _routes_for(server, await server.connection.list_tools())
        except BaseException:
            await server.connection.end_session(grace_seconds=0)
            raise

    async def _retry_waiting(self) -> None:
        """
        Try each server left out at startup again on its own schedule, until it
        is in or the router closes.

        Each starts at its `retry_seconds` and doubles the wait after every
        failure, up to its `retry_max_seconds`: an expensive server is not
        pulled along by a cheap one's interval, and one that is down for good
        is asked ever more rarely rather than every half minute for ever.
        """
        while self._waiting:
            due = min(retry.due for retry in self._waiting)
            await asyncio.sleep(max(0.0, due - time.monotonic()))
            for retry in [retry for retry in self._waiting if retry.due <= time.monotonic()]:
                try:
                    routes = await self._learn_routes(retry.server)
                except Exception as exc:
                    retry.back_off()
                    logger.info(
                        "Tool server still unavailable",
                        extra={"server": retry.server.connection.name, "error": repr(exc), "next_in": retry.delay},
                    )
                    continue
                self._waiting.remove(retry)
                await self._admit(retry.server, routes)

    def _leave_out(self, server: ToolServer, failure: BaseException) -> None:
        if server.required:
            raise failure
        logger.warning("Tool server left out", extra={"server": server.connection.name, "error": repr(failure)})

    async def _admit(self, server: ToolServer, routes: list[_Route]) -> None:
        taken = [route.description.name for route in routes if route.description.name in self._routes]
        if taken:
            conflict = ToolNameConflict(f"{', '.join(taken)} already offered by another server")
            await server.connection.close()
            self._leave_out(server, conflict)
            return
        self._started.append(server)
        self._routes.update((route.description.name, route) for route in routes)
        self.revision += 1
        logger.info(
            "Tool server connected",
            extra={"server": server.connection.name, "tools": self.names_from(server)},
        )


def _routes_for(server: ToolServer, tools: list[mcp_types.Tool]) -> list[_Route]:
    """
    The tools of one server this application offers, under their public names.

    A tool is skipped, with a warning, when the policy does not list it, when
    the policy has nothing to check on it, or when its public name is one the
    model's API would refuse — losing one tool is better than losing the server.

    The server's instructions ride on its first tool only. Every description is
    sent with every model call, so the same paragraph on seven tools was paid
    for seven times a round.
    """
    name = server.connection.name
    offered: list[mcp_types.Tool] = []
    for tool in tools:
        public_name = f"{server.prefix}{tool.name}"
        if not server.policy.permits_tool(tool.name):
            continue
        if not server.policy.can_hold(tool.input_schema):
            logger.warning("Tool not offered: its policy has nothing to check on it", extra={"server": name, "tool": tool.name})
        elif not _PUBLIC_NAME.match(public_name):
            logger.warning("Tool not offered: its name is not usable", extra={"server": name, "tool": public_name})
        else:
            offered.append(tool)

    public_names = [f"{server.prefix}{tool.name}" for tool in offered]
    unmatched = set(server.result_notes) - {tool.name for tool in offered}
    if unmatched:
        logger.warning(
            "Result notes for tools this server does not offer",
            extra={"server": name, "tools": sorted(unmatched)},
        )
    routes: list[_Route] = []
    for index, tool in enumerate(offered):
        description = tool.description or ""
        if index == 0 and server.instructions:
            description = (
                f"{description}\n\n{server.instructions} "
                f"(This applies to every one of: {', '.join(public_names)}.)"
            ).strip()
        routes.append(
            _Route(
                server=server,
                remote_name=tool.name,
                result_note=server.result_notes.get(tool.name),
                accepted=accepted_arguments(tool.input_schema),
                description=ToolDescription(
                    name=public_names[index],
                    description=description,
                    input_schema=dict(tool.input_schema),
                    progress_code=server.progress_code,
                ),
            )
        )
    return routes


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
