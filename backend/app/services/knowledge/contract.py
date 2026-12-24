"""
What the chat needs from whatever knows the CV.

Two answers to "how does the model know the CV" sit behind this, each in a
package of its own, and nothing outside them knows which one is running:

- `rag` — retrieval. The model is given tools to search the index and open a
  record, and reads only what it asked for. Cheap per call, and only as good
  as the searches the model thinks to make: a missed search is a wrong "the CV
  does not say".
- `cag` — the whole corpus in context. Every record goes into the system
  prompt, and the provider's prompt cache keeps that prefix, so it is paid for
  in full once and at the cached rate after. Nothing can be missed by a search,
  because there is none; the price is a long prompt on every call.

A mode contributes to a turn in exactly two places, and this is them: tool
servers for the router, and a section of the system prompt. Retrieval fills the
first and leaves the second empty; the full context does the reverse. The chat
turn takes the section as a string and the tools as tools, so it never learns
which mode produced them.

A `Protocol` rather than a base class: the modes share no code, and neither has
to import this module to be one.
"""

from collections.abc import Sequence
from typing import Protocol

from app.services.tools.router import ToolServer


class CVKnowledge(Protocol):
    """How the chat knows the CV, built once at startup and shared by every turn."""

    @property
    def mode(self) -> str:
        """The `CV_KNOWLEDGE` value that selects it, for logs and eval reports."""
        ...

    async def load(self) -> None:
        """
        Read the corpus. Called by the lifespan, before the port is bound.

        Raises on an empty corpus, in every mode: a server with no CV cannot
        answer anything, and failing here turns a broken resources mount into
        a failed deploy rather than a live site that denies everything.
        """
        ...

    def tool_servers(self) -> Sequence[ToolServer]:
        """The CV's tool servers, for the router to start beside the optional ones. May be none."""
        ...

    def system_prompt_section(self) -> str:
        """Text the system prompt carries about the CV, after the prompt itself. May be empty."""
        ...
