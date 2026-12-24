"""
Retrieval: the model searches the CV with tools and reads what it opens.

This was the only mode until full context (`knowledge/cag`) joined it and,
having measured better, replaced it as the default. It stays for a corpus that
outgrows the context window, or a model without cheap cached input.

Everything retrieval-specific lives in this package — the search (`search.py`)
and the MCP server the model reaches it through (`cv_entries.py`) — so
switching it off leaves nothing of it running.
"""

from pathlib import Path

from app.services.knowledge.rag import cv_entries
from app.services.knowledge.rag.search import CVSearch
from app.services.tools.connection import InProcessConnection
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolServer

MODE = "rag"


def cv_tool_server(search: CVSearch) -> ToolServer:
    """
    The CV's tools, required and unprefixed, with how to use them.

    Required, because in this mode a chat that cannot read the CV has nothing
    to say. Unprefixed, because they are the chat's own and the names the evals
    use.
    """
    return ToolServer(
        connection=InProcessConnection(cv_entries.CVEntriesServer(search).server),
        policy=ToolPolicy(),
        progress_code=cv_entries.PROGRESS_CODE,
        instructions=cv_entries.INSTRUCTIONS,
        required=True,
    )


class RagKnowledge:
    """The CV as a search index behind two tools. Adds nothing to the system prompt."""

    mode = MODE

    def __init__(self, resources_dir: Path) -> None:
        self.search = CVSearch(resources_dir)

    async def load(self) -> None:
        await self.search.load()

    def tool_servers(self) -> tuple[ToolServer, ...]:
        return (cv_tool_server(self.search),)

    def system_prompt_section(self) -> str:
        # How to use the tools rides on the tools (cv_entries.INSTRUCTIONS),
        # so the prompt has nothing to add.
        return ""
