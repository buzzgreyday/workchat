"""
What the chat sees of a tool, and nothing about where it runs.

These are the only names the chat package imports from here. They carry no MCP
types and no OpenAI types: the router speaks MCP below this line, and the
chat's adapter speaks OpenAI above it, and neither leaks through.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

# The progress codes a tool may announce — the ones the frontend has words for,
# in frontend/src/types/sse.ts and lib/copy.ts. The frontend drops a code it
# does not know, so a server configured with one would leave the hirer's
# progress line standing still; the config refuses it instead, and a test keeps
# this list and the frontend's in step. A new code goes in both, words first.
KNOWLEDGE_LOOKUP = "knowledge_lookup"
CODE_LOOKUP = "code_lookup"
STATS_LOOKUP = "stats_lookup"
PROGRESS_CODES = frozenset({KNOWLEDGE_LOOKUP, CODE_LOOKUP, STATS_LOOKUP})
# What a tool announces when nothing says otherwise.
DEFAULT_PROGRESS_CODE = KNOWLEDGE_LOOKUP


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
    """
    Anything that can list tools and run one by name.

    `revision` changes whenever the list of tools does — a server that was
    unreachable at startup coming back — so a caller caching the list can tell
    when to build it again.
    """

    revision: int

    def list_tools(self) -> list[ToolDescription]: ...

    def describe(self, name: str) -> ToolDescription | None: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome: ...
