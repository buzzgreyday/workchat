"""
The tool-server file: what makes a server load, skip, or stop startup.
"""
import json

import pytest

from app.common.config import BACKEND_DIR
from app.services.tools.config import ToolServerConfigError, load_tool_servers

GITHUB = {
    "url": "https://example.test/mcp/",
    "headers": {"Authorization": "Bearer ${GITHUB_MCP_TOKEN}"},
    "progress_code": "code_lookup",
    "policy": {
        "allowed_tools": ["get_file_contents"],
        "allowed_arguments": {"owner": ["Octo-Owner"]},
        "search_owners": ["octo-owner"],
        "max_result_chars": 100,
    },
}


async def load(tmp_path, document, environ=None):
    path = tmp_path / "tool-servers.json"
    path.write_text(document if isinstance(document, str) else json.dumps(document))
    return await load_tool_servers(path, environ or {})


async def test_a_secret_is_filled_from_the_environment(tmp_path):
    (server,) = await load(tmp_path, {"servers": {"github": GITHUB}}, {"GITHUB_MCP_TOKEN": "t0ken"})
    assert server.name == "github"
    assert server.headers["Authorization"] == "Bearer t0ken"
    assert server.progress_code == "code_lookup"
    assert server.policy.allowed_tools == frozenset({"get_file_contents"})
    assert server.policy.allowed_arguments["owner"] == frozenset({"octo-owner"})


async def test_a_server_without_its_secret_is_switched_off_not_fatal(tmp_path):
    assert await load(tmp_path, {"servers": {"github": GITHUB}}) == ()


async def test_an_empty_secret_counts_as_unset(tmp_path):
    assert await load(tmp_path, {"servers": {"github": GITHUB}}, {"GITHUB_MCP_TOKEN": ""}) == ()


async def test_malformed_json_stops_startup(tmp_path):
    with pytest.raises(ToolServerConfigError, match="not valid JSON"):
        await load(tmp_path, "{nope")


async def test_a_misspelt_key_stops_startup(tmp_path):
    """A typo would otherwise run the server without the limit it meant to set."""
    entry = {**GITHUB, "policy": {**GITHUB["policy"], "max_result_char": 5}}
    with pytest.raises(ToolServerConfigError, match="max_result_char"):
        await load(tmp_path, {"servers": {"github": entry}}, {"GITHUB_MCP_TOKEN": "t"})


async def test_a_mistake_fails_even_while_the_server_is_switched_off(tmp_path):
    """Dev and CI run without a token; a typo must fail there, not on the first deploy that has one."""
    entry = {**GITHUB, "polcy": GITHUB["policy"]}
    with pytest.raises(ToolServerConfigError, match="polcy"):
        await load(tmp_path, {"servers": {"github": entry}})


async def test_the_committed_file_is_valid_with_nothing_set():
    """The same check CI gets: no token, no owner, and still no mistake."""
    assert await load_tool_servers(BACKEND_DIR / "tool-servers.json", {}) == ()


@pytest.mark.parametrize(
    "change",
    [
        {"transport": "stdio"},
        {"url": None},
        {"progress_code": "Code Lookup"},
        {"progress_code": "docs_lookup"},
        {"policy": {"max_result_chars": True}},
        {"policy": {"max_result_chars": 0}},
        {"policy": {"allowed_tools": "get_file_contents"}},
    ],
)
async def test_values_that_cannot_work_stop_startup(tmp_path, change):
    with pytest.raises(ToolServerConfigError):
        await load(tmp_path, {"servers": {"github": {**GITHUB, **change}}}, {"GITHUB_MCP_TOKEN": "t"})


async def test_a_missing_file_stops_startup(tmp_path):
    with pytest.raises(ToolServerConfigError, match="not found"):
        await load_tool_servers(tmp_path / "absent.json", {})


async def test_a_variable_fills_any_string_in_the_entry(tmp_path):
    """Whose server it is lives in the environment, not in a committed file."""
    entry = {
        **GITHUB,
        "instructions": "Only ${GITHUB_OWNER}'s repositories.",
        "policy": {"allowed_arguments": {"owner": ["${GITHUB_OWNER}"]}, "search_owners": ["${GITHUB_OWNER}"]},
    }
    (server,) = await load(
        tmp_path, {"servers": {"github": entry}}, {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "Octo-Owner"}
    )
    assert server.instructions == "Only Octo-Owner's repositories."
    assert server.policy.allowed_arguments["owner"] == frozenset({"octo-owner"})
    assert server.policy.search_owners == ("Octo-Owner",)


async def test_the_committed_file_loads(tmp_path):
    """The file the deploy ships with, which is also how GitHub is described."""
    environ = {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"}
    (github,) = await load_tool_servers(BACKEND_DIR / "tool-servers.json", environ)
    assert github.headers["X-MCP-Readonly"] == "true"
    assert github.policy.allowed_arguments["owner"] == frozenset({"octo-owner"})
    assert github.policy.search_owners == ("octo-owner",)
    assert "octo-owner" in github.instructions
    assert github.progress_code == "code_lookup"


async def test_the_committed_file_names_no_owner_of_its_own(tmp_path):
    """Without an owner set, GitHub stays off rather than reading anyone's."""
    assert await load_tool_servers(BACKEND_DIR / "tool-servers.json", {"GITHUB_MCP_TOKEN": "t"}) == ()
