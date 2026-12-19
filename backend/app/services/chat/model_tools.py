"""
Tools, as the model is offered and calls them.

Everything OpenAI-shaped about tools lives here: the function schemas, the JSON
strings a tool call's arguments arrive as, the dataclasses the streaming parser
assembles. Where a tool runs and what it does is not this module's business —
it asks a `ToolProvider`, and the provider could be anything that can list
tools and run one.
"""

import json
from dataclasses import dataclass

from openai.types.chat import ChatCompletionFunctionToolParam

from app.common.logging.logging import logger
from app.services.tools import DEFAULT_PROGRESS_CODE, ToolDescription, ToolProvider


@dataclass(frozen=True, slots=True)
class ToolCallFunction:
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class ToolCall:
    """
    One tool call, assembled from streaming deltas.

    `id` and `name` are optional because a provider sends them across chunks and
    may never complete one. They were typed `str` while being seeded `None`,
    which is how a `tool_call_id: None` could reach the next request.
    """

    id: str | None
    function: ToolCallFunction

    @property
    def is_runnable(self) -> bool:
        return bool(self.id) and bool(self.function.name)


class ModelTools:
    """What the model may call, and what it gets back."""

    def __init__(self, provider: ToolProvider) -> None:
        """
        Over a provider whose tools are already known — the router has started.

        The schemas are built here, once: they go with every model call of
        every turn, and the tools behind them do not change until restart.
        """
        self._provider = provider
        self._schemas = [_as_function(tool) for tool in provider.list_tools()]

    def schemas(self) -> list[ChatCompletionFunctionToolParam]:
        return self._schemas

    def progress_code(self, name: str) -> str:
        tool = self._provider.describe(name)
        # A tool the provider cannot describe is one the model invented; it
        # still gets a code the frontend knows, so the progress line moves.
        return tool.progress_code if tool else DEFAULT_PROGRESS_CODE

    async def run(self, name: str, arguments: str) -> str:
        """
        Run one tool and render its result as the string a tool message carries.

        Never raises: whatever goes wrong, the model gets text it can read and
        act on, because the alternative is a turn that dies on a malformed
        argument the model could have corrected.
        """
        try:
            parsed = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            logger.warning("Model sent unparseable tool arguments", extra={"tool": name})
            return f"Error: the arguments for '{name}' were not valid JSON. Send them again as a JSON object."

        if not isinstance(parsed, dict):
            return f"Error: the arguments for '{name}' must be a JSON object."

        outcome = await self._provider.call_tool(name, parsed)
        return outcome.text


def _as_function(tool: ToolDescription) -> ChatCompletionFunctionToolParam:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": dict(tool.input_schema),
        },
    }
