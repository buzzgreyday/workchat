"""
The GitHub statistics server, against a GitHub that lives in this file.

Driven through the router and an in-process session, the way a turn calls it,
with GitHub's HTTP answered by `FakeGitHub` — so what is tested is the counting,
the privacy filter, the cache and the errors, and no test reaches the network.
"""
import asyncio
import json

import httpx2
import pytest

from app.services.tools.connection import InProcessConnection
from app.services.tools.github_stats import MAX_REPOSITORIES, GitHubStatsServer, GitHubStatsSettings
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolRouter, ToolServer

OWNER = "octo-owner"


def repository_contributions(name: str, private: bool, total: int, days: list[tuple[str, int]] | None = None) -> dict:
    """One repository's entry in a GraphQL *ContributionsByRepository list."""
    contributions: dict = {"totalCount": total}
    if days is not None:
        contributions["pageInfo"] = {"hasNextPage": False}
        contributions["nodes"] = [{"occurredAt": f"{day}T08:00:00Z", "commitCount": count} for day, count in days]
    return {"repository": {"nameWithOwner": name, "isPrivate": private}, "contributions": contributions}


class FakeGitHub:
    """GitHub's REST and GraphQL answers for one owner, and a record of what was asked."""

    def __init__(self) -> None:
        self.refusal: httpx2.Response | None = None
        self.requests: list[str] = []
        self.authorization: set[str] = set()
        self.commit_repositories = [
            repository_contributions("octo-owner/workchat", False, 7, [("2026-11-02", 3), ("2026-12-01", 4)]),
            repository_contributions("octo-owner/site", False, 3, [("2026-11-20", 3)]),
            repository_contributions("octo-owner/secret", True, 50, [("2026-11-21", 50)]),
        ]

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(f"{request.method} {request.url.path}")
        self.authorization.add(request.headers.get("Authorization", ""))
        if self.refusal is not None:
            return self.refusal
        if request.url.path == f"/users/{OWNER}/repos":
            return httpx2.Response(200, json=self.repositories())
        if request.url.path.endswith("/graphql"):
            body = json.loads(request.content)
            if "contributionsCollection" in body["query"]:
                return httpx2.Response(200, json=self.contributions(body))
            return httpx2.Response(200, json=self.repository_languages(body))
        return httpx2.Response(404, json={"message": "Not Found"})

    @staticmethod
    def repositories() -> list[dict]:
        return [
            {"name": "workchat", "fork": False, "language": "Python", "stargazers_count": 3, "forks_count": 1,
             "size": 900, "created_at": "2026-08-08T00:00:00Z", "pushed_at": "2026-12-18T00:00:00Z",
             "html_url": "https://github.com/octo-owner/workchat", "topics": ["fastapi"]},
            {"name": "site", "fork": False, "language": "TypeScript", "stargazers_count": 1, "forks_count": 0,
             "size": 300, "created_at": "2026-01-01T00:00:00Z", "pushed_at": "2026-12-01T00:00:00Z",
             "html_url": "https://github.com/octo-owner/site", "topics": []},
            {"name": "someone-elses-lib", "fork": True, "language": "Go", "stargazers_count": 0, "forks_count": 0,
             "size": 50, "created_at": "2025-01-01T00:00:00Z", "pushed_at": "2025-02-01T00:00:00Z",
             "html_url": "https://github.com/octo-owner/someone-elses-lib", "topics": []},
        ]

    @staticmethod
    def repository_languages(body: dict) -> dict:
        """GraphQL's repositories-with-languages, one page; a fork among them."""
        assert body["variables"]["login"] == OWNER
        languages = {
            "workchat": {"Python": 600, "TypeScript": 200},
            "site": {"TypeScript": 200},
            "someone-elses-lib": {"Go": 999},
        }
        return {
            "data": {
                "repositoryOwner": {
                    "repositories": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [
                            {
                                "name": name,
                                "isFork": name == "someone-elses-lib",
                                "languages": {
                                    "edges": [{"size": size, "node": {"name": lang}} for lang, size in langs.items()]
                                },
                            }
                            for name, langs in languages.items()
                        ],
                    }
                }
            }
        }

    def contributions(self, body: dict) -> dict:
        assert body["variables"]["login"] == OWNER
        return {
            "data": {
                "user": {
                    "contributionsCollection": {
                        "startedAt": "2025-12-19T00:00:00Z",
                        "endedAt": "2026-12-19T00:00:00Z",
                        "commitContributionsByRepository": self.commit_repositories,
                        "pullRequestContributionsByRepository": [
                            repository_contributions("octo-owner/workchat", False, 4),
                            repository_contributions("octo-owner/secret", True, 20),
                        ],
                        "issueContributionsByRepository": [repository_contributions("octo-owner/site", False, 1)],
                        "pullRequestReviewContributionsByRepository": [
                            repository_contributions("octo-owner/secret", True, 9),
                        ],
                    }
                }
            }
        }


SETTINGS = GitHubStatsSettings(owner=OWNER, token="t0ken")


@pytest.fixture
def github():
    return FakeGitHub()


async def started(github: FakeGitHub) -> ToolRouter:
    stats = GitHubStatsServer(SETTINGS, transport=httpx2.MockTransport(github))
    router = ToolRouter()
    await router.start(
        [ToolServer(InProcessConnection(stats.server), ToolPolicy(), "stats_lookup", prefix="github_stats_")]
    )
    return router


@pytest.fixture
async def router(github):
    router = await started(github)
    try:
        yield router
    finally:
        await router.close()


async def call(router: ToolRouter, tool: str, **arguments) -> dict:
    outcome = await router.call_tool(f"github_stats_{tool}", arguments)
    assert not outcome.is_error, outcome.text
    return json.loads(outcome.text)


async def refused(router: ToolRouter, tool: str, **arguments) -> str:
    outcome = await router.call_tool(f"github_stats_{tool}", arguments)
    assert outcome.is_error, outcome.text
    return outcome.text


# --- the tools ----------------------------------------------------------------


async def test_three_tools_are_offered_under_the_server_s_name(router):
    assert [tool.name for tool in router.list_tools()] == [
        "github_stats_repositories",
        "github_stats_languages",
        "github_stats_contributions",
    ]
    assert all(tool.progress_code == "stats_lookup" for tool in router.list_tools())


async def test_repositories_are_counted_without_forks(router, github):
    result = await call(router, "repositories")
    assert result["repository_count"] == 2
    assert result["total_stars"] == 4
    assert [repo["name"] for repo in result["repositories"]] == ["workchat", "site"]
    assert result["main_languages"] == {"Python": 1, "TypeScript": 1}
    assert github.authorization == {"Bearer t0ken"}


async def test_forks_are_listed_only_when_asked_for(router):
    result = await call(router, "repositories", include_forks=True)
    assert result["repository_count"] == 3


async def test_languages_are_shares_across_own_repositories(router):
    result = await call(router, "languages")
    assert result["languages"] == [
        {"language": "Python", "bytes": 600, "percent": 60.0},
        {"language": "TypeScript", "bytes": 400, "percent": 40.0},
    ]
    assert "forks excluded" in result["scope"]


async def test_languages_for_one_repository(router, github):
    result = await call(router, "languages", repo="Site")
    assert result["languages"] == [{"language": "TypeScript", "bytes": 200, "percent": 100.0}]
    assert result["scope"] == "repository site"
    assert github.requests == ["POST /graphql"]


async def test_languages_for_all_and_for_one_share_one_request(router, github):
    """One GraphQL page for every repository, where REST took a request each."""
    await call(router, "languages")
    await call(router, "languages", repo="workchat")
    assert github.requests == ["POST /graphql"]


# --- the repository argument --------------------------------------------------


@pytest.mark.parametrize("repo", ["x/../../someone-else/project", "../x", "..", "a?b=c", "a#b", "a b"])
async def test_a_repository_that_is_not_a_name_never_reaches_a_path(router, github, repo):
    """`x/../../someone-else/project` would resolve to someone else's repository."""
    assert "is not a repository name" in await refused(router, "languages", repo=repo)
    assert all(request in ("POST /graphql", f"GET /users/{OWNER}/repos") for request in github.requests)


async def test_a_valid_name_that_is_not_the_owner_s_is_refused(router, github):
    assert "has no public repository called 'linux'" in await refused(router, "languages", repo="linux")
    assert all(request in ("POST /graphql", f"GET /users/{OWNER}/repos") for request in github.requests)


# --- contributions ------------------------------------------------------------


async def test_every_contribution_total_is_built_from_public_repositories(router):
    """The private repository's 50 commits, 20 PRs and 9 reviews must not reach a hirer in any figure."""
    result = await call(router, "contributions")
    assert result["commits"] == 10
    assert result["pull_requests"] == 4
    assert result["issues"] == 1
    assert result["reviews"] == 0
    assert result["commits_by_repository"] == {"octo-owner/workchat": 7, "octo-owner/site": 3}
    assert result["commits_by_month"] == {"2026-11": 6, "2026-12": 4}
    assert "secret" not in json.dumps(result)
    assert result["note"] == "Public contributions only."


async def test_reaching_github_s_repository_limit_is_said(router, github):
    github.commit_repositories = [
        repository_contributions(f"octo-owner/r{i}", False, 1, [("2026-11-01", 1)]) for i in range(MAX_REPOSITORIES)
    ]
    result = await call(router, "contributions")
    assert "may be an undercount" in result["note"]


async def test_a_year_outside_github_s_life_is_refused(router):
    assert "calendar year" in await refused(router, "contributions", year=1999)


async def test_a_second_ask_is_answered_from_the_cache(router, github):
    await call(router, "repositories")
    asked = len(github.requests)
    await call(router, "repositories")
    assert len(github.requests) == asked


# --- GitHub saying no ---------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(429, json={"message": "Too many requests"}),
        httpx2.Response(403, headers={"x-ratelimit-remaining": "0"}, json={"message": "API rate limit exceeded"}),
        httpx2.Response(403, json={"message": "You have exceeded a secondary rate limit."}),
    ],
)
async def test_a_rate_limit_is_said_as_one(github, response):
    github.refusal = response
    router = await started(github)
    try:
        assert "rate limit" in await refused(router, "repositories")
    finally:
        await router.close()


async def test_a_403_that_is_not_a_rate_limit_is_not_called_one(github):
    """Waiting does not fix a token without access; 'try again later' would mislead for ever."""
    github.refusal = httpx2.Response(
        403, headers={"x-ratelimit-remaining": "4999"}, json={"message": "Resource not accessible by personal access token"}
    )
    router = await started(github)
    try:
        text = await refused(router, "repositories")
    finally:
        await router.close()
    assert "refused access" in text
    assert "rate limit" not in text


# --- settings -----------------------------------------------------------------


def test_settings_take_their_defaults_from_one_place():
    settings = GitHubStatsSettings.from_options({"owner": OWNER, "token": "t"})
    assert settings.api_url == "https://api.github.com"
    assert settings.cache_seconds == 3600


@pytest.mark.parametrize(
    "options",
    [
        {"token": "t"},
        {"owner": OWNER},
        {"owner": OWNER, "token": "t", "colour": "blue"},
        {"owner": OWNER, "token": "t", "cache_seconds": 0},
        {"owner": OWNER, "token": "t", "cache_entries": True},
        {"owner": OWNER, "token": "t", "cache_seconds": True},
        {"owner": OWNER, "token": "t", "request_timeout_seconds": "fast"},
        {"owner": OWNER, "token": "t", "api_url": "http://api.github.com"},
    ],
)
def test_settings_that_cannot_work_are_refused(options):
    with pytest.raises(ValueError):
        GitHubStatsSettings.from_options(options)


def test_an_option_still_saying_a_variable_is_judged_once_it_is_filled():
    """Checked as written, switched off or not: `${VAR}` cannot be judged yet, so it passes."""
    GitHubStatsSettings.from_options(
        {"owner": "${GITHUB_OWNER}", "token": "${T}", "api_url": "${GHE_URL}", "cache_seconds": "${CACHE}"}
    )


def test_a_filled_number_may_arrive_as_a_string():
    settings = GitHubStatsSettings.from_options(
        {"owner": OWNER, "token": "t", "cache_seconds": "600", "request_timeout_seconds": "2.5"}
    )
    assert settings.cache_seconds == 600
    assert settings.request_timeout_seconds == 2.5


# --- arguments as models send them -------------------------------------------


async def test_include_forks_as_the_string_false_does_not_include_them(router):
    """A non-empty string is truthy; forks of others' projects would be credited to the owner."""
    result = await call(router, "repositories", include_forks="false")
    assert result["repository_count"] == 2


# --- the cache ----------------------------------------------------------------


async def test_arguments_no_tool_reads_do_not_make_new_cache_entries(router, github):
    await call(router, "repositories")
    asked = len(github.requests)
    await call(router, "repositories", include_forks=False, colour="blue")
    await call(router, "repositories", include_forks="no")
    assert len(github.requests) == asked


async def test_the_cache_holds_a_bounded_number_of_answers(github):
    settings = GitHubStatsSettings(owner=OWNER, token="t0ken", cache_entries=2)
    stats = GitHubStatsServer(settings, transport=httpx2.MockTransport(github))
    router = ToolRouter()
    await router.start([ToolServer(InProcessConnection(stats.server), ToolPolicy(), "stats_lookup", prefix="s_")])
    try:
        for year in (2024, 2025, 2026):
            await router.call_tool("s_contributions", {"year": year})
        asked = len(github.requests)
        await router.call_tool("s_contributions", {"year": 2024})  # pushed out by the later two
        assert len(github.requests) == asked + 1
        await router.call_tool("s_contributions", {"year": 2026})  # still held
        assert len(github.requests) == asked + 1
    finally:
        await router.close()


async def test_the_repository_list_is_fetched_once_for_every_tool_that_needs_it(router, github):
    """Three calls in one round, concurrently: one listing, not three."""
    await asyncio.gather(
        router.call_tool("github_stats_repositories", {}),
        router.call_tool("github_stats_languages", {}),
        router.call_tool("github_stats_languages", {"repo": "site"}),
    )
    assert github.requests.count(f"GET /users/{OWNER}/repos") == 1



@pytest.mark.parametrize("year", [2025, "2025", " 2025 "])
async def test_a_year_may_come_as_a_number_or_as_text(router, year):
    result = await call(router, "contributions", year=year)
    assert result["commits"] == 10


@pytest.mark.parametrize("year", [[2025], {"y": 2025}, "last year", True])
async def test_a_year_that_is_not_one_is_refused_in_words(router, year):
    assert "calendar year" in await refused(router, "contributions", year=year)


async def test_graphql_goes_to_its_own_configured_address(github):
    """On GitHub Enterprise GraphQL is a sibling of the REST address, not under it."""
    settings = GitHubStatsSettings.from_options({
        "owner": OWNER, "token": "t0ken",
        "api_url": "https://ghe.example.test/api/v3", "graphql_url": "https://ghe.example.test/api/graphql",
    })
    asked: list[str] = []
    recorder = RecordingTransport(github, asked)
    stats = GitHubStatsServer(settings, transport=httpx2.MockTransport(recorder))
    router = ToolRouter()
    await router.start([ToolServer(InProcessConnection(stats.server), ToolPolicy(), "stats_lookup", prefix="s_")])
    try:
        await router.call_tool("s_contributions", {})
        await router.call_tool("s_repositories", {})
    finally:
        await router.close()
    assert asked == ["https://ghe.example.test/api/graphql", "https://ghe.example.test/api/v3/users/octo-owner/repos"]


class RecordingTransport:
    """Passes requests on to `github`, noting each full address."""

    def __init__(self, github: FakeGitHub, asked: list[str]) -> None:
        self.github = github
        self.asked = asked

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(str(request.url.copy_with(query=None)))
        return self.github(request)


@pytest.mark.parametrize("url", ["http://ghe.example.test/api/graphql", "ghe.example.test/api/graphql"])
def test_a_graphql_address_that_is_not_https_is_refused(url):
    with pytest.raises(ValueError, match="graphql_url"):
        GitHubStatsSettings.from_options({"owner": OWNER, "token": "t", "graphql_url": url})



def test_an_enterprise_api_url_without_its_graphql_url_is_refused():
    """The default GraphQL address is github.com's; the Enterprise token must not go there."""
    with pytest.raises(ValueError, match="graphql_url"):
        GitHubStatsSettings.from_options({"owner": OWNER, "token": "t", "api_url": "https://ghe.example.test/api/v3"})


def test_the_default_api_url_needs_no_graphql_url():
    GitHubStatsSettings.from_options({"owner": OWNER, "token": "t", "api_url": "https://api.github.com"})


async def test_languages_work_for_an_organisation(github):
    """The query asks for a repository owner, which a person and an organisation both are."""
    router = await started(github)
    try:
        result = await call(router, "languages")
    finally:
        await router.close()
    assert result["languages"][0]["language"] == "Python"
