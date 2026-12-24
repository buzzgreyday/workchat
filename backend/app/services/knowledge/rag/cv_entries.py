"""
The CV, served as an MCP server inside this process.

The descriptions and the `note` written into each search result are prompt
engineering, not schema: they are what steers the model toward opening an entry
rather than answering from its summary, and the evals measure them. They live
here, beside the tools they describe, and the search service stays arguable
about on its own terms.

Part of the retrieval mode (`knowledge/rag`): the full-context mode has no
tools for the CV at all, so these exist only while retrieval is switched on.

A low-level `Server` rather than the decorator-driven one, so each input schema
is written out exactly — the `tag` enum is the corpus's tags, known only once
the index has loaded.
"""

import json
from typing import Any

import mcp_types
from mcp.server import Server, ServerRequestContext

from app.services.knowledge.rag.search import CVSearch, SearchHit
from app.services.tools.provider import KNOWLEDGE_LOOKUP

SERVER_NAME = "cv_entries"
PROGRESS_CODE = KNOWLEDGE_LOOKUP
SEARCH_TOOL = "search_entry_index"
READ_TOOL = "read_entry_full"
CONTACT_TAG = "contact"

INSTRUCTIONS = (
    "Search the CV before answering any question about the person it belongs to, even "
    "one that looks general. Open a record in full only when its summary looks relevant "
    "to the question. If a search comes back thin, search again with broader or different "
    "words - 'backend' as well as 'server-side', or a specific technology's name - before "
    "saying the CV does not cover it. For contact details, search with the tag "
    f"'{CONTACT_TAG}' and give exactly what the record says; never invent any."
)
"""
How to use the CV's tools, sent with them — the steering that depends on the
tools rather than on the chat's voice. It lived in the system prompt, which is
not in the repository: a rename meant editing a file on the server by hand,
and nothing noticed when the two disagreed. Here it is reviewed, tested and
deployed with the tools it describes. The prompt keeps saying what the chat is
for; this says how its tools get there.
"""

_SEARCH_DESCRIPTION = (
    "Search CV records by free-text query and/or tag. Searches full entry content, "
    "not just title/summary. Returns {count, matches}, where each match is a "
    f"lightweight summary (file, title, tags, dates, summary), not full content — "
    f"call {READ_TOOL} for the detail behind a promising summary. "
    "Matches are ordered best first, and 'matched_words' says how many of the "
    "query's words that record contains: trust a 3/3 far more than a 1/3, which "
    "is often just a common word. Very common words are ignored in the query. "
    "A count of 0 means nothing in the CV mentions it: say so rather than inferring."
)
_READ_DESCRIPTION = (
    "Fetch the full markdown content for one CV record, given the record's file name exactly "
    f"as a {SEARCH_TOOL} result lists it (for example iedi.md). It reads CV records only — "
    "never a file in a code repository, whatever its path; a repository's files are read "
    "with that repository's own tool. Call it whenever a record matched every word of the query, "
    "and whenever the question asks for depth rather than existence — 'tell me more', "
    "'go into detail', 'why', 'elaborate', or any specific fact about a record. "
    "Search results carry a summary of what each record is about, which is not the "
    "same as what it says."
)


class CVEntriesServer:
    """The CV's two tools: search the index of entries, and read one in full."""

    def __init__(self, search: CVSearch) -> None:
        self._search = search
        self.server: Server[Any] = Server(
            SERVER_NAME,
            on_list_tools=self.list_tools,
            on_call_tool=self.call_tool,
        )

    async def list_tools(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.PaginatedRequestParams | None
    ) -> mcp_types.ListToolsResult:
        return mcp_types.ListToolsResult(
            tools=[
                mcp_types.Tool(
                    name=SEARCH_TOOL,
                    description=_SEARCH_DESCRIPTION,
                    input_schema={
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "Free-text search over the full entry content"},
                            "tag": {
                                "type": "string",
                                "description": "Filter by a specific tag",
                                "enum": await self._search.tags(),
                            },
                        },
                    },
                ),
                mcp_types.Tool(
                    name=READ_TOOL,
                    description=_READ_DESCRIPTION,
                    input_schema={
                        "type": "object",
                        "properties": {"file": {"type": "string"}},
                        "required": ["file"],
                    },
                ),
            ]
        )

    async def call_tool(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult:
        arguments = params.arguments or {}
        if params.name == SEARCH_TOOL:
            hits = await self._search.search(
                query=str(arguments.get("query", "")),
                tag=str(arguments.get("tag", "")),
            )
            return _text(render_search_results(hits))
        if params.name == READ_TOOL:
            file = str(arguments.get("file", ""))
            entry = await self._search.entry(file)
            if entry is None:
                return _text(_no_such_record(file), is_error=True)
            return _text(entry)
        return _text(f"Unknown tool: {params.name}", is_error=True)


def render_search_results(hits: list[SearchHit]) -> str:
    """
    Search results as the model reads them.

    The `note` is the load-bearing part. A record carrying every word of the
    query is the one the question is about, and answering from its summary —
    which describes the record, not the question — is where the wrong answers
    came from.
    """
    if not hits:
        # Returning every record was indistinguishable from a precise hit:
        # the model got the whole CV, assumed the search had worked, and
        # inferred an answer rather than saying nothing was recorded.
        return json.dumps(
            {
                "count": 0,
                "matches": [],
                "note": (
                    "No CV record mentions this. Say so plainly rather than "
                    "inferring an answer — but you may search again with "
                    "different wording if the term has a common synonym."
                ),
            },
            indent=2,
        )

    matches: list[dict[str, Any]] = []
    for hit in hits:
        match: dict[str, Any] = {
            "file": hit.file,
            "type": hit.type,
            "title": hit.title,
            "tags": hit.tags,
            "dates": hit.dates,
            "summary": hit.summary,
        }
        if hit.matched is not None:
            match["matched_words"] = f"{hit.matched}/{hit.of}"
        matches.append(match)

    strong = [hit.file for hit in hits if hit.matched_all]
    if strong:
        note = (
            f"Contains every word of this query: {', '.join(strong)}. "
            f"Call {READ_TOOL} on these before answering. A summary says "
            "what a record is about; the answer to a specific question is in "
            "the entry."
        )
    else:
        note = (
            "Nothing matched the whole query — these are partial hits, best "
            f"first. Open the top ones with {READ_TOOL} rather than "
            "concluding anything from a summary."
        )
    note += (
        " If the question asks for depth — 'tell us more', 'go into detail', "
        "'why', 'elaborate' — a summary cannot answer it at all: fetch the "
        "entry and answer from what it actually says."
    )

    return json.dumps({"count": len(matches), "matches": matches, "note": note}, indent=2)


def _no_such_record(file: str) -> str:
    """
    What the model is told when `file` is not a CV record — in words it can act on.

    A path with a directory in it is not a mistyped record but a file from a code
    repository, which the model reached for with the wrong tool: production's
    model did, four times in one turn, and answered without the code. The CV
    server names no other server's tools, so it says what to use, not its name.
    """
    if "/" in file:
        return (
            f"Error: '{file}' is not a CV record — it is a path in a code repository, which this "
            "tool cannot read. Read it with the repository file tool instead, giving the owner, "
            f"repository and path. CV records are the file names {SEARCH_TOOL} lists, such as iedi.md."
        )
    return f"Error: no such file '{file}'. CV records are the file names {SEARCH_TOOL} lists."


def _text(text: str, *, is_error: bool = False) -> mcp_types.CallToolResult:
    return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=text)], is_error=is_error)
