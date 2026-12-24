"""
The tool-server file: what makes a server load, skip, or stop startup.
"""
import json

import pytest

from app.common.config import BACKEND_DIR
from app.services.tools.config import ToolServerConfigError, ToolServersConfig, load_tool_servers

COMMITTED = BACKEND_DIR / "tool-servers.json"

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

STATS = {
    "enabled": True,
    "progress_code": "stats_lookup",
    "instructions": "Counted figures for ${GITHUB_OWNER}.",
    "options": {"owner": "${GITHUB_OWNER}", "token": "${GITHUB_MCP_TOKEN}"},
}

BOTH_SET = {"GITHUB_MCP_TOKEN": "t0ken", "GITHUB_OWNER": "octo-owner"}


async def load(tmp_path, document, environ=None):
    path = tmp_path / "tool-servers.json"
    path.write_text(document if isinstance(document, str) else json.dumps(document))
    return await load_tool_servers(path, environ or {})


def remote(entry):
    return {"remote": {"github": entry}}


def in_process(entry, name="github_stats"):
    return {"in_process": {name: entry}}


# --- remote servers -----------------------------------------------------------


async def test_a_secret_is_filled_from_the_environment(tmp_path):
    loaded = await load(tmp_path, remote(GITHUB), {"GITHUB_MCP_TOKEN": "t0ken"})
    (server,) = loaded.remote
    assert server.name == "github"
    assert server.headers["Authorization"] == "Bearer t0ken"
    assert server.progress_code == "code_lookup"
    assert server.policy.allowed_tools == frozenset({"get_file_contents"})
    assert server.policy.allowed_arguments["owner"] == frozenset({"octo-owner"})


async def test_a_server_without_its_secret_is_switched_off_not_fatal(tmp_path):
    assert await load(tmp_path, remote(GITHUB)) == ToolServersConfig()


async def test_an_empty_secret_counts_as_unset(tmp_path):
    assert await load(tmp_path, remote(GITHUB), {"GITHUB_MCP_TOKEN": ""}) == ToolServersConfig()


async def test_malformed_json_stops_startup(tmp_path):
    with pytest.raises(ToolServerConfigError, match="not valid JSON"):
        await load(tmp_path, "{nope")


async def test_a_misspelt_key_stops_startup(tmp_path):
    """A typo would otherwise run the server without the limit it meant to set."""
    entry = {**GITHUB, "policy": {**GITHUB["policy"], "max_result_char": 5}}
    with pytest.raises(ToolServerConfigError, match="max_result_char"):
        await load(tmp_path, remote(entry), {"GITHUB_MCP_TOKEN": "t"})


async def test_a_mistake_fails_even_while_the_server_is_switched_off(tmp_path):
    """Dev and CI run without a token; a typo must fail there, not on the first deploy that has one."""
    entry = {**GITHUB, "polcy": GITHUB["policy"]}
    with pytest.raises(ToolServerConfigError, match="polcy"):
        await load(tmp_path, remote(entry))


async def test_an_unknown_section_stops_startup(tmp_path):
    """The old single `servers` section, say: it would otherwise be silently ignored."""
    with pytest.raises(ToolServerConfigError, match="servers"):
        await load(tmp_path, {"servers": {"github": GITHUB}})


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
        await load(tmp_path, remote({**GITHUB, **change}), {"GITHUB_MCP_TOKEN": "t"})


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
    loaded = await load(tmp_path, remote(entry), {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "Octo-Owner"})
    (server,) = loaded.remote
    assert server.instructions == "Only Octo-Owner's repositories."
    assert server.policy.allowed_arguments["owner"] == frozenset({"octo-owner"})
    assert server.policy.search_owners == ("Octo-Owner",)


# --- in-process servers -------------------------------------------------------


async def test_an_in_process_server_switched_on_is_loaded_with_its_options(tmp_path):
    loaded = await load(tmp_path, in_process(STATS), BOTH_SET)
    (stats,) = loaded.in_process
    assert stats.name == "github_stats"
    assert stats.options == {"owner": "octo-owner", "token": "t0ken"}
    assert stats.progress_code == "stats_lookup"
    assert stats.instructions == "Counted figures for octo-owner."


async def test_an_in_process_server_switched_off_is_not_loaded(tmp_path):
    loaded = await load(tmp_path, in_process({**STATS, "enabled": False}), BOTH_SET)
    assert loaded.in_process == ()


async def test_switched_off_needs_no_variables(tmp_path):
    """Off is off: no warning about a token it would not use."""
    assert await load(tmp_path, in_process({**STATS, "enabled": False})) == ToolServersConfig()


async def test_switched_on_without_its_variables_is_skipped_not_fatal(tmp_path):
    assert await load(tmp_path, in_process(STATS), {"GITHUB_OWNER": "octo-owner"}) == ToolServersConfig()


async def test_the_cv_server_cannot_be_configured(tmp_path):
    """It is not optional, so no entry may name it — not even to switch it on."""
    with pytest.raises(ToolServerConfigError, match="not one this application has"):
        await load(tmp_path, in_process({"enabled": False, "options": {}}, name="cv_entries"), BOTH_SET)


@pytest.mark.parametrize(
    "change",
    [
        {"enabled": "yes"},
        {"options": {"owner": "x"}},
        {"options": {"owner": "x", "token": "y", "colour": "z"}},
        {"progress_code": "docs_lookup"},
        {"url": "https://example.test"},
    ],
)
async def test_an_in_process_entry_that_cannot_work_stops_startup_even_switched_off(tmp_path, change):
    entry = {**STATS, "enabled": False, **change}
    with pytest.raises(ToolServerConfigError):
        await load(tmp_path, in_process(entry), BOTH_SET)


async def test_enabled_is_required(tmp_path):
    entry = {key: value for key, value in STATS.items() if key != "enabled"}
    with pytest.raises(ToolServerConfigError, match="enabled"):
        await load(tmp_path, in_process(entry), BOTH_SET)


# --- the committed file -------------------------------------------------------


async def test_the_committed_file_loads(tmp_path):
    """The file the deploy ships with: statistics on, GitHub's own server read-only."""
    loaded = await load_tool_servers(COMMITTED, {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"})
    (github,) = loaded.remote
    assert github.headers["X-MCP-Readonly"] == "true"
    assert github.policy.allowed_arguments["owner"] == frozenset({"octo-owner"})
    assert github.policy.search_owners == ("octo-owner",)
    assert "octo-owner" in github.instructions
    assert github.progress_code == "code_lookup"
    (stats,) = loaded.in_process
    assert stats.name == "github_stats"
    assert stats.options["owner"] == "octo-owner"
    assert stats.progress_code == "stats_lookup"


async def test_the_committed_file_names_no_owner_of_its_own():
    """Without an owner set, nothing GitHub-related starts rather than reading anyone's."""
    loaded = await load_tool_servers(COMMITTED, {"GITHUB_MCP_TOKEN": "t"})
    assert (loaded.remote, loaded.in_process) == ((), ())


async def test_the_committed_file_is_valid_with_nothing_set():
    """The same check CI gets: no token, no owner, and still no mistake."""
    loaded = await load_tool_servers(COMMITTED, {})
    assert (loaded.remote, loaded.in_process) == ((), ())


async def test_a_refused_pattern_that_is_not_a_pattern_stops_startup(tmp_path):
    entry = {**GITHUB, "policy": {**GITHUB["policy"], "refused_query_patterns": ["(unclosed"]}}
    with pytest.raises(ToolServerConfigError, match="not a valid pattern"):
        await load(tmp_path, remote(entry))


async def test_the_committed_file_refuses_syntax_that_widens_a_search():
    from app.services.tools.policy import PolicyViolation

    loaded = await load_tool_servers(COMMITTED, {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"})
    (github,) = loaded.remote
    with pytest.raises(PolicyViolation):
        github.policy.check({"query": "user:octo-owner OR api_key"}, frozenset({"query"}))


async def test_the_committed_statistics_options_are_valid():
    loaded = await load_tool_servers(COMMITTED, {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"})
    (stats,) = loaded.in_process
    assert stats.options["cache_seconds"] == 3600


async def test_an_in_process_server_takes_a_policy(tmp_path):
    entry = {**STATS, "policy": {"max_result_chars": 500}}
    (stats,) = (await load(tmp_path, in_process(entry), BOTH_SET)).in_process
    assert stats.policy.max_result_chars == 500


async def test_an_argument_pattern_that_is_not_a_pattern_stops_startup(tmp_path):
    entry = {**GITHUB, "policy": {**GITHUB["policy"], "argument_patterns": {"repo": "(unclosed"}}}
    with pytest.raises(ToolServerConfigError, match="not a valid pattern"):
        await load(tmp_path, remote(entry))


async def test_an_in_process_option_may_be_a_variable_of_any_kind(tmp_path):
    """`${VAR}` in a numeric or URL option is judged once filled, not refused as written."""
    entry = {**STATS, "options": {
        **STATS["options"], "api_url": "${GHE_URL}", "graphql_url": "${GHE_GRAPHQL}", "cache_seconds": "${CACHE}",
    }}
    environ = {
        **BOTH_SET, "GHE_URL": "https://ghe.example.test/api/v3",
        "GHE_GRAPHQL": "https://ghe.example.test/api/graphql", "CACHE": "120",
    }
    (stats,) = (await load(tmp_path, in_process(entry), environ)).in_process
    assert stats.options["cache_seconds"] == "120"


async def test_a_filled_option_that_cannot_work_still_stops_startup(tmp_path):
    entry = {**STATS, "options": {**STATS["options"], "api_url": "${GHE_URL}"}}
    with pytest.raises(ToolServerConfigError, match="https"):
        await load(tmp_path, in_process(entry), {**BOTH_SET, "GHE_URL": "http://insecure.test"})


async def test_the_committed_file_keeps_paths_inside_the_owner_s_repositories():
    from app.services.tools.policy import PolicyViolation

    loaded = await load_tool_servers(COMMITTED, {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"})
    (github,) = loaded.remote
    takes = frozenset({"owner", "repo", "path"})
    for arguments in (
        {"owner": "octo-owner", "repo": "../someone-else/project"},
        {"owner": "octo-owner", "repo": "workchat", "path": "../../someone-else/x/README.md"},
    ):
        with pytest.raises(PolicyViolation):
            github.policy.check(arguments, takes)
    (stats,) = loaded.in_process
    assert stats.policy.max_result_chars == 20000



async def test_a_server_s_connection_patience_is_configured(tmp_path):
    entry = {**GITHUB, "connection": {"call_timeout_seconds": 12, "retry_seconds": "45"}}
    (server,) = (await load(tmp_path, remote(entry), {"GITHUB_MCP_TOKEN": "t"})).remote
    assert server.connection.call_timeout_seconds == 12
    assert server.connection.retry_seconds == 45
    assert server.connection.connect_timeout_seconds == 15  # the default, untouched


@pytest.mark.parametrize("connection", [{"call_timeout_seconds": 0}, {"retry_seconds": "soon"}, {"timeout": 5}])
async def test_connection_settings_that_cannot_work_stop_startup(tmp_path, connection):
    entry = {**STATS, "connection": connection}
    with pytest.raises(ToolServerConfigError, match="connection"):
        await load(tmp_path, in_process(entry), BOTH_SET)


# --- the budget ---------------------------------------------------------------


async def test_without_a_budget_section_a_link_gets_the_default(tmp_path):
    budget = (await load(tmp_path, {})).budget
    assert budget.for_grant("link") == 40_000
    assert budget.for_grant("trial") == 40_000  # no number of its own: the link's


async def test_each_kind_of_grant_may_have_its_own_budget(tmp_path):
    document = {"budget": {"tool_results_chars": {"link": 30000, "trial": "5000"}}}
    budget = (await load(tmp_path, document)).budget
    assert budget.for_grant("link") == 30_000
    assert budget.for_grant("trial") == 5_000


async def test_a_budget_may_come_from_the_environment(tmp_path):
    document = {"budget": {"tool_results_chars": {"link": "${LINK_BUDGET}"}}}
    budget = (await load(tmp_path, document, {"LINK_BUDGET": "12000"})).budget
    assert budget.for_grant("link") == 12_000


async def test_a_budget_s_missing_variable_stops_startup(tmp_path):
    """A server can be switched off for want of a variable; a budget has no 'off'."""
    document = {"budget": {"tool_results_chars": {"link": "${LINK_BUDGET}"}}}
    with pytest.raises(ToolServerConfigError, match="LINK_BUDGET"):
        await load(tmp_path, document)


@pytest.mark.parametrize(
    "budget",
    [
        {"tool_results_chars": {"guest": 100}},
        {"tool_results_chars": {"link": -1}},
        {"tool_results_chars": {"link": "lots"}},
        {"tool_results_chars": [40000]},
        {"tool_result_chars": {"link": 100}},
    ],
)
async def test_a_budget_that_cannot_work_stops_startup(tmp_path, budget):
    with pytest.raises(ToolServerConfigError):
        await load(tmp_path, {"budget": budget})


async def test_the_committed_budget_is_tighter_for_trials():
    """A trial is any stranger's, and a few questions long anyway."""
    budget = (await load_tool_servers(COMMITTED, {})).budget
    assert budget.for_grant("trial") < budget.for_grant("link")



async def test_a_budget_smaller_than_one_result_stops_startup(tmp_path):
    """One fetched result could not stay in it: the model would fetch, lose and fetch it again."""
    document = {**remote(GITHUB), "budget": {"tool_results_chars": {"link": 50}}}  # GITHUB caps results at 100
    with pytest.raises(ToolServerConfigError, match="less than the 100 characters"):
        await load(tmp_path, document)


async def test_the_cap_check_covers_servers_that_are_switched_off(tmp_path):
    """So CI, where no server is on, catches it too."""
    document = {**in_process({**STATS, "enabled": False, "policy": {"max_result_chars": 500}}),
                "budget": {"tool_results_chars": {"link": 400}}}
    with pytest.raises(ToolServerConfigError, match="max_result_chars"):
        await load(tmp_path, document)


@pytest.mark.parametrize("fraction", [0, 1.5, "half", float("nan")])
async def test_a_trim_fraction_outside_zero_to_one_stops_startup(tmp_path, fraction):
    with pytest.raises(ToolServerConfigError, match="trim_to_fraction"):
        await load(tmp_path, {"budget": {"trim_to_fraction": fraction}})


async def test_the_trim_fraction_is_configured(tmp_path):
    assert (await load(tmp_path, {"budget": {"trim_to_fraction": 0.75}})).budget.trim_to_fraction == 0.75


async def test_retry_max_below_retry_stops_startup(tmp_path):
    entry = {**GITHUB, "connection": {"retry_seconds": 60, "retry_max_seconds": 30}}
    with pytest.raises(ToolServerConfigError, match="retry_max_seconds"):
        await load(tmp_path, remote(entry), {"GITHUB_MCP_TOKEN": "t"})


async def test_result_notes_are_configured_per_tool(tmp_path):
    entry = {**GITHUB, "result_notes": {"get_file_contents": "Quote ${GITHUB_OWNER}'s code."}}
    loaded = await load(tmp_path, remote(entry), {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"})
    assert loaded.remote[0].result_notes == {"get_file_contents": "Quote octo-owner's code."}


async def test_a_result_note_that_is_not_text_stops_startup(tmp_path):
    entry = {**GITHUB, "result_notes": {"get_file_contents": ["quote"]}}
    with pytest.raises(ToolServerConfigError, match="result_notes"):
        await load(tmp_path, remote(entry), {"GITHUB_MCP_TOKEN": "t"})


async def test_the_committed_file_asks_for_code_to_be_quoted():
    loaded = await load_tool_servers(COMMITTED, {"GITHUB_MCP_TOKEN": "t", "GITHUB_OWNER": "octo-owner"})
    (github,) = loaded.remote
    note = github.result_notes["get_file_contents"]
    assert "fenced code block" in note
    # The path after the language is what the chat's code view shows above
    # the code (frontend/src/components/chat/Markdown.tsx reads it).
    assert "```python backend/app/main.py" in note
