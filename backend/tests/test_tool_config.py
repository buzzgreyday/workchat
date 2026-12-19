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
        "allowed_arguments": {"owner": ["BuzzGreyday"]},
        "search_owners": ["buzzgreyday"],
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
    assert server.policy.allowed_arguments["owner"] == frozenset({"buzzgreyday"})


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


@pytest.mark.parametrize(
    "change",
    [
        {"transport": "stdio"},
        {"url": None},
        {"progress_code": "Code Lookup"},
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


async def test_the_committed_file_loads(tmp_path):
    """The file the deploy ships with, which is also how GitHub is described."""
    (github,) = await load_tool_servers(BACKEND_DIR / "tool-servers.json", {"GITHUB_MCP_TOKEN": "t"})
    assert github.headers["X-MCP-Readonly"] == "true"
    assert github.policy.allowed_arguments["owner"] == frozenset({"buzzgreyday"})
    assert github.progress_code == "code_lookup"
