"""
A server's limits, with nothing but a dict: no server, no session, no network.
"""
import pytest

from app.services.tools.policy import PolicyViolation, ToolPolicy

GITHUB = ToolPolicy(
    allowed_tools=frozenset({"get_file_contents", "search_code"}),
    allowed_arguments={"owner": frozenset({"octo-owner"})},
    search_owners=("octo-owner",),
    max_result_chars=10,
)


def test_only_listed_tools_are_offered():
    assert GITHUB.permits_tool("get_file_contents")
    assert not GITHUB.permits_tool("create_issue")


def test_no_list_offers_everything():
    assert ToolPolicy().permits_tool("anything")


def test_an_allowed_owner_passes_whatever_its_case():
    args = {"owner": "Octo-Owner", "repo": "workchat"}
    assert GITHUB.check(args) == args


def test_another_owner_is_refused_in_words_the_model_can_act_on():
    with pytest.raises(PolicyViolation, match="Only these are: octo-owner"):
        GITHUB.check({"owner": "someone-else", "repo": "linux"})


def test_an_unscoped_query_is_scoped_to_the_owner():
    assert GITHUB.check({"query": "FastAPI lifespan"})["query"] == "FastAPI lifespan user:octo-owner"


def test_a_query_scoped_to_the_owner_is_left_alone():
    query = "lifespan repo:octo-owner/workchat"
    assert GITHUB.check({"query": query})["query"] == query


@pytest.mark.parametrize("query", ["lifespan user:someone-else", "x org:elsewhere", "y repo:someone-else/project"])
def test_a_query_naming_another_owner_is_refused(query):
    """Appending our qualifier would not help: GitHub ORs the owners together."""
    with pytest.raises(PolicyViolation, match="someone-else|elsewhere"):
        GITHUB.check({"query": query})


def test_a_query_mixing_owners_is_refused():
    with pytest.raises(PolicyViolation):
        GITHUB.check({"query": "x user:octo-owner user:someone-else"})


def test_a_long_result_is_cut_and_says_so():
    trimmed = GITHUB.trim("x" * 25)
    assert trimmed.startswith("x" * 10 + "\n")
    assert "25 characters" in trimmed


def test_a_short_result_is_untouched():
    assert GITHUB.trim("short") == "short"
