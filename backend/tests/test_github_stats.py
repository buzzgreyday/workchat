"""
The GitHub statistics server, against a GitHub that lives in this file.

Driven through the router and an in-process session, the way a turn calls it,
with GitHub's HTTP answered by `FakeGitHub` — so what is tested is the counting,
the privacy filter, the cache and the errors, and no test reaches the network.
"""
import json

import httpx
import pytest

from app.services.tools.connection import InProcessConnection
from app.services.tools.github_stats import GitHubStatsServer
from app.services.tools.policy import ToolPolicy
from app.services.tools.router import ToolRouter, ToolServer

OWNER = "octo-owner"


class FakeGitHub:
    """GitHub's REST and GraphQL answers for one owner, and a record of what was asked."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[str] = []
        self.authorization: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(f"{request.method} {request.url.path}")
        self.authorization.add(request.headers.get("Authorization", ""))
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "rate limited"})
        if request.url.path == f"/users/{OWNER}/repos":
            return httpx.Response(200, json=self.repositories())
        if request.url.path.endswith("/languages"):
            return httpx.Response(200, json=self.languages(request.url.path.split("/")[3]))
        if request.url.path == "/graphql":
            return httpx.Response(200, json=self.contributions(json.loads(request.content)))
        return httpx.Response(404, json={"message": "Not Found"})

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
    def languages(repo: str) -> dict[str, int]:
        return {"workchat": {"Python": 600, "TypeScript": 200}, "site": {"TypeScript": 200}}.get(repo, {"Go": 999})

    @staticmethod
    def contributions(body: dict) -> dict:
        assert body["variables"]["login"] == OWNER
        return {
            "data": {
                "user": {
                    "contributionsCollection": {
                        "startedAt": "2025-12-19T00:00:00Z",
                        "endedAt": "2026-12-19T00:00:00Z",
                        "totalCommitContributions": 10,
                        "totalPullRequestContributions": 4,
                        "totalIssueContributions": 1,
                        "totalPullRequestReviewContributions": 0,
                        "totalRepositoryContributions": 2,
                        "commitContributionsByRepository": [
                            repository_commits("octo-owner/workchat", False, [("2026-11-02", 3), ("2026-12-01", 4)]),
                            repository_commits("octo-owner/site", False, [("2026-11-20", 3)]),
                            repository_commits("octo-owner/secret", True, [("2026-11-21", 50)]),
                        ],
                    }
                }
            }
        }


def repository_commits(name: str, private: bool, days: list[tuple[str, int]]) -> dict:
    """One repository's entry in GraphQL's commitContributionsByRepository."""
    return {
        "repository": {"nameWithOwner": name, "isPrivate": private},
        "contributions": {
            "totalCount": sum(count for _, count in days),
            "pageInfo": {"hasNextPage": False},
            "nodes": [{"occurredAt": f"{day}T08:00:00Z", "commitCount": count} for day, count in days],
        },
    }


@pytest.fixture
def github():
    return FakeGitHub()


async def started(github: FakeGitHub) -> ToolRouter:
    stats = GitHubStatsServer(owner=OWNER, token="t0ken", transport=httpx.MockTransport(github))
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
    result = await call(router, "languages", repo="site")
    assert result["languages"] == [{"language": "TypeScript", "bytes": 200, "percent": 100.0}]
    assert github.requests == [f"GET /repos/{OWNER}/site/languages"]


async def test_contributions_leave_private_work_out(router):
    """A private repository's 50 commits must not reach a hirer, in any figure."""
    result = await call(router, "contributions")
    assert result["commits"] == 10
    assert result["pull_requests"] == 4
    assert result["commits_by_repository"] == {"octo-owner/workchat": 7, "octo-owner/site": 3}
    assert result["commits_by_month"] == {"2026-11": 6, "2026-12": 4}
    assert "secret" not in json.dumps(result)


async def test_a_year_outside_github_s_life_is_refused(router):
    outcome = await router.call_tool("github_stats_contributions", {"year": 1999})
    assert outcome.is_error
    assert "calendar year" in outcome.text


async def test_a_second_ask_is_answered_from_the_cache(router, github):
    await call(router, "repositories")
    asked = len(github.requests)
    await call(router, "repositories")
    assert len(github.requests) == asked


async def test_a_rate_limit_is_said_in_words_the_model_can_pass_on(github):
    github.status = 403
    router = await started(github)
    try:
        outcome = await router.call_tool("github_stats_repositories", {})
    finally:
        await router.close()
    assert outcome.is_error
    assert "rate limit" in outcome.text
