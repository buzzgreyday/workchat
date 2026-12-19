"""
A server's limits, with nothing but a dict: no server, no session, no network.
"""
import re

import pytest

from app.services.tools.policy import PolicyViolation, ToolPolicy, accepted_arguments

# The patterns the committed tool-servers.json refuses, so these tests exercise
# the configuration that ships rather than one written for them.
REFUSED = tuple(re.compile(p) for p in (r"\bOR\b", r"\bNOT\b", r"\bAND\b", r"(^|\s)-", r"[()]"))

GITHUB = ToolPolicy(
    allowed_tools=frozenset({"get_file_contents", "search_code"}),
    allowed_arguments={"owner": frozenset({"octo-owner"})},
    search_owners=("octo-owner",),
    refused_query_patterns=REFUSED,
    max_result_chars=10,
)

TAKES_OWNER = frozenset({"owner", "repo", "path"})
TAKES_QUERY = frozenset({"query"})


def query(text: str) -> str:
    return GITHUB.check({"query": text}, TAKES_QUERY)["query"]


# --- tools --------------------------------------------------------------------


def test_only_listed_tools_are_offered():
    assert GITHUB.permits_tool("get_file_contents")
    assert not GITHUB.permits_tool("create_issue")


def test_no_list_offers_everything():
    assert ToolPolicy().permits_tool("anything")


def test_a_tool_taking_a_guarded_argument_can_be_held():
    assert GITHUB.can_hold({"properties": {"owner": {}, "repo": {}}})
    assert GITHUB.can_hold({"properties": {"query": {}}})


def test_a_tool_taking_none_of_them_cannot():
    assert not GITHUB.can_hold({"properties": {"q": {}}})
    assert not GITHUB.can_hold({})


def test_a_policy_without_limits_holds_anything():
    assert ToolPolicy().can_hold({})


def test_accepted_arguments_are_read_from_the_schema():
    assert accepted_arguments({"properties": {"owner": {}, "repo": {}}}) == frozenset({"owner", "repo"})
    assert accepted_arguments({}) == frozenset()


# --- arguments ----------------------------------------------------------------


def test_an_allowed_owner_passes_whatever_its_case():
    args = {"owner": "Octo-Owner", "repo": "workchat"}
    assert GITHUB.check(args, TAKES_OWNER) == args


def test_another_owner_is_refused_in_words_the_model_can_act_on():
    with pytest.raises(PolicyViolation, match="Only these are: octo-owner"):
        GITHUB.check({"owner": "someone-else", "repo": "project"}, TAKES_OWNER)


def test_an_omitted_owner_is_refused_when_the_tool_takes_one():
    """Left out, it would default to whatever the server chose — not the owner."""
    with pytest.raises(PolicyViolation, match="'owner' is required"):
        GITHUB.check({"repo": "workchat"}, TAKES_OWNER)


def test_a_tool_that_takes_no_owner_is_not_asked_for_one():
    assert GITHUB.check({"query": "fastapi"}, TAKES_QUERY) == {"query": "fastapi user:octo-owner"}


# --- search queries -----------------------------------------------------------


def test_an_unscoped_query_is_scoped_to_the_owner():
    assert query("FastAPI lifespan") == "FastAPI lifespan user:octo-owner"


def test_a_query_scoped_to_the_owner_is_left_alone():
    assert query("lifespan repo:octo-owner/workchat") == "lifespan repo:octo-owner/workchat"


@pytest.mark.parametrize("text", ["lifespan user:someone-else", "x org:elsewhere", "y repo:someone-else/project"])
def test_a_query_naming_another_owner_is_refused(text):
    with pytest.raises(PolicyViolation, match="someone-else|elsewhere"):
        query(text)


def test_a_query_mixing_owners_is_refused():
    with pytest.raises(PolicyViolation):
        query("x user:octo-owner user:someone-else")


@pytest.mark.parametrize(
    "text",
    [
        "password -user:octo-owner",          # excludes the owner: searches everyone else
        "password NOT user:octo-owner",
        "password NOT (user:octo-owner)",     # the same, through a bracket
        "secret -(user:octo-owner)",
        "user:octo-owner OR api_key",         # names the owner, then ORs it away
        "api_key AND (user:octo-owner)",
        "x -repo:octo-owner/a",
    ],
)
def test_syntax_that_could_widen_a_query_is_refused(text):
    """Refused for its syntax, before anyone tries to work out what it means."""
    with pytest.raises(PolicyViolation, match="search syntax is not available"):
        query(text)


@pytest.mark.parametrize("text", ["full-stack developer", "not working", "or else", "Python and Go"])
def test_ordinary_words_are_not_operators(text):
    """A hyphen inside a word, and lower-case and/or/not, are just words."""
    assert query(text) == f"{text} user:octo-owner"


@pytest.mark.parametrize("text", ['foo,user:someone-else', 'foo "x"user:someone-else', '"user:octo-owner" x'])
def test_a_qualifier_stuck_to_other_text_is_refused(text):
    """Phrase or qualifier, depending on GitHub's tokenizer: refused rather than guessed at."""
    with pytest.raises(PolicyViolation, match="must stand on its own"):
        query(text)


# --- argument patterns --------------------------------------------------------

PATTERNED = ToolPolicy(
    allowed_arguments={"owner": frozenset({"octo-owner"})},
    argument_patterns={
        "repo": re.compile(r"^(?!\.{1,2}$)[A-Za-z0-9_.-]{1,100}$"),
        "path": re.compile(r"^(?!.*(^|/)\.\.(/|$))[^?#\\]{0,500}$"),
    },
)


@pytest.mark.parametrize(
    "arguments",
    [
        {"owner": "octo-owner", "repo": "../someone-else/project"},
        {"owner": "octo-owner", "repo": ".."},
        {"owner": "octo-owner", "repo": "workchat", "path": "../../someone-else/project/README.md"},
        {"owner": "octo-owner", "repo": "workchat", "path": "docs/../../x"},
        {"owner": "octo-owner", "repo": "workchat", "path": "README.md?ref=x"},
    ],
)
def test_an_argument_that_could_leave_the_owner_s_repositories_is_refused(arguments):
    """The owner matches, but `..` would resolve past it on the server's side."""
    with pytest.raises(PolicyViolation, match="is not a valid"):
        PATTERNED.check(arguments, TAKES_OWNER)


def test_ordinary_repositories_and_paths_pass():
    arguments = {"owner": "octo-owner", "repo": "work.chat-2", "path": ".github/workflows/ci.yml"}
    assert PATTERNED.check(arguments, TAKES_OWNER) == arguments


def test_without_refused_patterns_nothing_is_refused_for_syntax():
    """What is refused is configuration, not code."""
    lenient = ToolPolicy(search_owners=("octo-owner",))
    assert lenient.check({"query": "a OR b"}, TAKES_QUERY)["query"] == "a OR b user:octo-owner"


# --- results ------------------------------------------------------------------


def test_a_long_result_is_cut_and_says_so():
    trimmed = GITHUB.trim("x" * 25)
    assert trimmed.startswith("x" * 10 + "\n")
    assert "25 characters" in trimmed


def test_a_short_result_is_untouched():
    assert GITHUB.trim("short") == "short"



@pytest.mark.parametrize("value", [["stars:>10000"], 42, {"q": "x"}, None])
def test_a_query_that_is_not_text_is_refused(value):
    """Scoping reads text; anything else would go out unscoped."""
    with pytest.raises(PolicyViolation, match="must be text"):
        GITHUB.check({"query": value}, TAKES_QUERY)
