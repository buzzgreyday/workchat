"""
What the chat sees of a tool, and nothing about where it runs.

These are the only names the chat package imports from here. They carry no MCP
types and no OpenAI types: the router speaks MCP below this line, and the
chat's adapter speaks OpenAI above it, and neither leaks through.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class ToolDescription:
    """
    One tool the model may call, under the name the model will use.

    `progress_code` is what the hirer is shown while it runs — a code, never a
    sentence, for the same reason as every other progress frame: the words are
    the frontend's.
    """

    name: str
    description: str
    input_schema: Mapping[str, Any]
    progress_code: str


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    """What a tool call came back with, as text the model can read."""

    text: str
    is_error: bool = False


class ToolProvider(Protocol):
    """Anything that can list tools and run one by name."""

    def list_tools(self) -> list[ToolDescription]: ...

    def describe(self, name: str) -> ToolDescription | None: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome: ...
