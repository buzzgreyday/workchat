"""
The CV's tools, as the model meets them: through the in-process MCP server,
the router and the OpenAI adapter, exactly as a turn calls them.

What the search finds is `test_search.py`'s business; this is about what the
model is handed and told, which is the part that steered it wrong before.
"""
import json

import pytest

from app.services.chat.model_tools import ModelTools
from app.services.knowledge.rag import CVSearch, cv_tool_server
from app.services.tools import open_tool_router


@pytest.fixture
async def tools(tmp_path):
    (tmp_path / "iedi.md").write_text(
        "---\ntitle: iEDI\ntype: experience\ntags: [monolith]\n"
        'dates: "2025"\nsummary: Backend work.\n---\n'
        "A monolith, not microservices.\n"
    )
    (tmp_path / "bio.md").write_text(
        "---\ntitle: Bio\ntype: bio\ntags: [philosophy]\nsummary: Background.\n---\n"
        "Background in philosophy.\n"
    )
    router = await open_tool_router([cv_tool_server(CVSearch(resources_dir=tmp_path))])
    try:
        yield ModelTools(router)
    finally:
        await router.close()


async def test_search_renders_count_and_matches(tools):
    out = json.loads(await tools.run("search_entry_index", '{"query": "monolith"}'))
    assert out["count"] == 1
    assert out["matches"][0]["file"] == "iedi.md"


async def test_a_miss_says_so_rather_than_returning_everything(tools):
    """
    The regression that mattered: returning the whole CV was indistinguishable
    from a precise hit, so the model inferred an answer instead of saying
    nothing was recorded.
    """
    out = json.loads(await tools.run("search_entry_index", '{"query": "terraform"}'))
    assert out["count"] == 0
    assert out["matches"] == []
    assert "no cv record mentions this" in out["note"].lower()


async def test_matched_words_is_rendered_for_the_model(tools):
    out = json.loads(await tools.run("search_entry_index", '{"query": "monolith microservices philosophy"}'))
    assert out["matches"][0]["matched_words"] == "2/3"
    assert out["matches"][1]["matched_words"] == "1/3"


async def test_a_whole_query_match_is_named_in_the_note(tools):
    """A record carrying every word is the one the question is about."""
    out = json.loads(await tools.run("search_entry_index", '{"query": "monolith microservices"}'))
    assert "iedi.md" in out["note"]
    assert "read_entry_full" in out["note"]


async def test_partial_hits_are_told_apart_from_whole_ones(tools):
    out = json.loads(await tools.run("search_entry_index", '{"query": "monolith philosophy"}'))
    assert "nothing matched the whole query" in out["note"].lower()


async def test_read_entry_full_returns_the_markdown(tools):
    assert "monolith" in await tools.run("read_entry_full", '{"file": "iedi.md"}')


async def test_read_entry_full_reports_a_missing_record_to_the_model(tools):
    out = await tools.run("read_entry_full", '{"file": "nope.md"}')
    assert out.startswith("Error:")


async def test_unparseable_arguments_tell_the_model_what_to_fix(tools):
    """
    It used to get "failed to execute" for a malformed argument, which is
    indistinguishable from the tool being broken — so it retried identically
    and burned a round.
    """
    out = await tools.run("search_entry_index", "{not json")
    assert "valid JSON" in out


async def test_unknown_tool_is_named(tools):
    assert await tools.run("teleport", "{}") == "Unknown tool: teleport"


async def test_schemas_offer_the_corpus_tags(tools):
    schemas = tools.schemas()
    names = [s["function"]["name"] for s in schemas]
    assert names == ["search_entry_index", "read_entry_full"]
    tags = schemas[0]["function"]["parameters"]["properties"]["tag"]["enum"]
    assert tags == ["monolith", "philosophy"]


async def test_both_tools_announce_a_cv_lookup(tools):
    assert tools.progress_code("search_entry_index") == "knowledge_lookup"
    assert tools.progress_code("read_entry_full") == "knowledge_lookup"


async def test_a_repository_path_is_told_to_use_the_repository_s_own_tool(tools):
    """Production's model reached for this tool with GitHub paths, and answered without the code."""
    out = await tools.run("read_entry_full", '{"file": "backend/app/services/auth/tokens.py"}')
    assert out.startswith("Error:")
    assert "code repository" in out
    assert "repository file tool" in out


def test_the_read_tool_says_it_reads_cv_records_only(tools):
    description = next(s["function"]["description"] for s in tools.schemas() if s["function"]["name"] == "read_entry_full")
    assert "CV records only" in description


def test_how_to_use_the_cv_travels_with_its_tools(tools):
    """It was in the system prompt, which is not in the repository; a rename left it stale."""
    search = next(s["function"]["description"] for s in tools.schemas() if s["function"]["name"] == "search_entry_index")
    assert "Search the CV before answering" in search
    assert "tag 'contact'" in search
    read = next(s["function"]["description"] for s in tools.schemas() if s["function"]["name"] == "read_entry_full")
    assert "Search the CV before answering" not in read
