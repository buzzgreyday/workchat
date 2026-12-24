"""Tool names in the system prompt, checked against what the servers offer."""

import logging

from app.factory import warn_on_unknown_tools
from app.services.knowledge.rag import CVSearch, cv_tool_server
from app.services.tools import open_tool_router, unknown_tool_mentions


def test_an_offered_name_passes():
    assert unknown_tool_mentions("Call search_entry_index first.", ["search_entry_index"]) == []


def test_a_renamed_tool_is_reported_once_in_order():
    text = "Use search_cv, then get_full_entry, then search_cv again."
    assert unknown_tool_mentions(text, ["search_entry_index"]) == ["search_cv", "get_full_entry"]


def test_plain_prose_names_nothing():
    text = "Michael's back-end work, his full-stack ability, and ${GITHUB_OWNER} are not tool names."
    assert unknown_tool_mentions(text, []) == []


def test_a_server_still_connecting_is_not_reported():
    text = "Open files with github_get_file_contents; never github_typo with stats_x."
    assert unknown_tool_mentions(text, [], ["github_"]) == ["stats_x"]


async def test_startup_warns_about_a_prompt_naming_a_missing_tool(tmp_path, caplog):
    (tmp_path / "bio.md").write_text("---\ntitle: Bio\ntype: bio\ntags: [x]\nsummary: s\n---\nBody.\n")
    router = await open_tool_router([cv_tool_server(CVSearch(resources_dir=tmp_path))])
    try:
        with caplog.at_level(logging.WARNING):
            warn_on_unknown_tools("Always search_cv first, then read_entry_full.", router)
    finally:
        await router.close()
    warnings = [r for r in caplog.records if r.message == "The system prompt names tools no server offers"]
    assert len(warnings) == 1
    assert warnings[0].names == ["search_cv"]


async def test_startup_says_nothing_about_a_prompt_naming_no_tools(tmp_path, caplog):
    (tmp_path / "bio.md").write_text("---\ntitle: Bio\ntype: bio\ntags: [x]\nsummary: s\n---\nBody.\n")
    router = await open_tool_router([cv_tool_server(CVSearch(resources_dir=tmp_path))])
    try:
        with caplog.at_level(logging.WARNING):
            warn_on_unknown_tools("Search the CV before answering.", router)
    finally:
        await router.close()
    assert not [r for r in caplog.records if r.message == "The system prompt names tools no server offers"]
