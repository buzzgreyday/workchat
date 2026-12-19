"""
Statistics about the owner's public GitHub work, already counted.

GitHub's own MCP server reads files and lists commits; it does not add anything
up. A model asked "how much Python has he written" would have to total a list of
numbers itself, and models are unreliable at that. This server calls GitHub's
REST and GraphQL APIs and hands back the totals, so the model reports a figure
rather than computing one.

Three tools: the owner's repositories, the language breakdown across them or one
of them, and contributions over a year. Every figure is about public work only.
GraphQL also reports how many contributions went to private repositories, and
its contribution calendar counts them in; neither is used, so nothing a hirer is
told discloses activity the owner has not made public.

Results are cached for an hour per question. The numbers change slowly, a
language breakdown costs a request per repository, and GitHub's statistics are
rate-limited per token — which is shared with the GitHub MCP server.

The owner is fixed when the server is built, from configuration. No tool takes
one, so there is nothing for a policy to check: these tools cannot be pointed at
anyone else.
"""

import asyncio
import json
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import mcp_types
from mcp.server import Server, ServerRequestContext

from app.common.logging.logging import logger

SERVER_NAME = "github_stats"
REPOSITORIES_TOOL = "repositories"
LANGUAGES_TOOL = "languages"
CONTRIBUTIONS_TOOL = "contributions"

API_URL = "https://api.github.com"
CACHE_SECONDS = 60 * 60
REQUEST_TIMEOUT_SECONDS = 15.0
# Language breakdowns are a request per repository; this many at once.
CONCURRENT_REQUESTS = 5

_CONTRIBUTIONS_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      startedAt
      endedAt
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      totalRepositoryContributions
      commitContributionsByRepository(maxRepositories: 100) {
        repository { nameWithOwner isPrivate }
        contributions(first: 100) {
          totalCount
          pageInfo { hasNextPage }
          nodes { occurredAt commitCount }
        }
      }
    }
  }
}
"""


class GitHubError(Exception):
    """GitHub refused or failed a request. The message is fit for the model."""


class GitHubStatsServer:
    """The owner's public GitHub numbers, as an MCP server."""

    def __init__(self, owner: str, token: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._owner = owner
        self._token = token
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        self._cache: dict[tuple[str, str], tuple[float, str]] = {}
        self.server: Server[Any] = Server(
            SERVER_NAME,
            lifespan=self._lifespan,
            on_list_tools=self.list_tools,
            on_call_tool=self.call_tool,
        )

    @classmethod
    def build(cls, options: Mapping[str, str]) -> Server[Any]:
        """The server, from its configured options: `owner` and `token`."""
        return cls(owner=options["owner"], token=options["token"]).server

    @asynccontextmanager
    async def _lifespan(self, server: Server[Any]) -> AsyncIterator[None]:
        """One HTTP client for the life of the session, closed with it."""
        async with httpx.AsyncClient(
            base_url=API_URL,
            transport=self._transport,
            timeout=REQUEST_TIMEOUT_SECONDS,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        ) as http:
            self._http = http
            try:
                yield
            finally:
                self._http = None

    async def list_tools(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.PaginatedRequestParams | None
    ) -> mcp_types.ListToolsResult:
        repo = {"type": "string", "description": "One repository's name, without the owner. Omit for all of them."}
        return mcp_types.ListToolsResult(
            tools=[
                mcp_types.Tool(
                    name=REPOSITORIES_TOOL,
                    description=(
                        "The owner's public GitHub repositories, each with its main language, stars, "
                        "forks, size, creation date and last push, plus totals. Forks of other people's "
                        "projects are left out unless include_forks is true."
                    ),
                    input_schema={
                        "type": "object",
                        "properties": {"include_forks": {"type": "boolean"}},
                    },
                ),
                mcp_types.Tool(
                    name=LANGUAGES_TOOL,
                    description=(
                        "How the owner's public code divides between programming languages, as a share "
                        "of bytes — GitHub's own measure, not lines — across all their own repositories "
                        "or in one. Use it for 'which languages', 'how much Python' questions."
                    ),
                    input_schema={"type": "object", "properties": {"repo": repo}},
                ),
                mcp_types.Tool(
                    name=CONTRIBUTIONS_TOOL,
                    description=(
                        "The owner's public GitHub activity over a year: commits, pull requests, issues "
                        "and reviews, commits per repository and per month. The last twelve months, or "
                        "a calendar year if one is given. Public contributions only."
                    ),
                    input_schema={
                        "type": "object",
                        "properties": {"year": {"type": "integer", "description": "A calendar year, e.g. 2026"}},
                    },
                ),
            ]
        )

    async def call_tool(
        self, ctx: ServerRequestContext[Any, Any], params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult:
        arguments = dict(params.arguments or {})
        key = (params.name, json.dumps(arguments, sort_keys=True))
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return _text(cached[1])
        try:
            if params.name == REPOSITORIES_TOOL:
                result = await self._repositories(include_forks=bool(arguments.get("include_forks", False)))
            elif params.name == LANGUAGES_TOOL:
                result = await self._languages(repo=str(arguments.get("repo") or ""))
            elif params.name == CONTRIBUTIONS_TOOL:
                result = await self._contributions(year=arguments.get("year"))
            else:
                return _text(f"Unknown tool: {params.name}", is_error=True)
        except GitHubError as exc:
            return _text(f"Error: {exc}", is_error=True)
        text = json.dumps(result, indent=2)
        self._cache[key] = (time.monotonic(), text)
        return _text(text)

    async def _repositories(self, include_forks: bool) -> dict[str, Any]:
        repos = [repo for repo in await self._own_repositories() if include_forks or not repo["fork"]]
        listed = [
            {
                "name": repo["name"],
                "description": repo.get("description"),
                "language": repo.get("language"),
                "stars": repo.get("stargazers_count", 0),
                "forks": repo.get("forks_count", 0),
                "size_kb": repo.get("size", 0),
                "created": (repo.get("created_at") or "")[:10],
                "last_push": (repo.get("pushed_at") or "")[:10],
                "archived": repo.get("archived", False),
                "is_fork": repo["fork"],
                "topics": repo.get("topics", []),
                "url": repo.get("html_url"),
            }
            for repo in sorted(repos, key=_last_push, reverse=True)
        ]
        return {
            "owner": self._owner,
            "repository_count": len(listed),
            "total_stars": sum(repo["stars"] for repo in listed),
            "total_forks": sum(repo["forks"] for repo in listed),
            "main_languages": dict(Counter(repo["language"] for repo in listed if repo["language"]).most_common()),
            "repositories": listed,
            "note": "Public repositories only, most recently pushed first.",
        }

    async def _languages(self, repo: str) -> dict[str, Any]:
        if repo:
            names = [repo]
        else:
            names = [r["name"] for r in await self._own_repositories() if not r["fork"]]
        limit = asyncio.Semaphore(CONCURRENT_REQUESTS)
        breakdowns = await asyncio.gather(*(self._repository_languages(name, limit) for name in names))
        totals: Counter[str] = Counter()
        for breakdown in breakdowns:
            totals.update(breakdown)
        all_bytes = sum(totals.values())
        return {
            "owner": self._owner,
            "scope": f"repository {repo}" if repo else f"{len(names)} public repositories (forks excluded)",
            "languages": [
                {"language": language, "bytes": count, "percent": round(100 * count / all_bytes, 1)}
                for language, count in totals.most_common()
            ],
            "note": "Shares of bytes of code, as GitHub measures them — not lines, and not time spent.",
        }

    async def _repository_languages(self, name: str, limit: asyncio.Semaphore) -> dict[str, int]:
        async with limit:
            languages: dict[str, int] = await self._get(f"/repos/{self._owner}/{name}/languages")
            return languages

    async def _contributions(self, year: Any) -> dict[str, Any]:
        if year is not None:
            if not isinstance(year, int) or not 2008 <= year <= datetime.now(UTC).year:
                raise GitHubError("year must be a calendar year between 2008 and this one")
            start = datetime(year, 1, 1, tzinfo=UTC)
            end = min(datetime(year, 12, 31, 23, 59, 59, tzinfo=UTC), datetime.now(UTC))
        else:
            end = datetime.now(UTC)
            start = end - timedelta(days=365)

        data = await self._graphql(
            _CONTRIBUTIONS_QUERY,
            {"login": self._owner, "from": start.isoformat(), "to": end.isoformat()},
        )
        user = data.get("user")
        if not user:
            raise GitHubError(f"GitHub has no user '{self._owner}'")
        collection = user["contributionsCollection"]

        public = [entry for entry in collection["commitContributionsByRepository"] if not entry["repository"]["isPrivate"]]
        per_month: dict[str, int] = defaultdict(int)
        complete = True
        for entry in public:
            contributions = entry["contributions"]
            complete = complete and not contributions["pageInfo"]["hasNextPage"]
            for day in contributions["nodes"]:
                per_month[day["occurredAt"][:7]] += day["commitCount"]

        return {
            "owner": self._owner,
            "from": collection["startedAt"][:10],
            "to": collection["endedAt"][:10],
            "commits": collection["totalCommitContributions"],
            "pull_requests": collection["totalPullRequestContributions"],
            "issues": collection["totalIssueContributions"],
            "reviews": collection["totalPullRequestReviewContributions"],
            "repositories_created": collection["totalRepositoryContributions"],
            "commits_by_repository": {
                entry["repository"]["nameWithOwner"]: entry["contributions"]["totalCount"] for entry in public
            },
            "commits_by_month": dict(sorted(per_month.items())),
            "note": (
                "Public contributions only. "
                + ("" if complete else
                   "Commits per month count at most 100 active days per repository, and some "
                   "repositories had more, so the monthly figures undercount; the totals are exact.")
            ),
        }

    async def _own_repositories(self) -> list[dict[str, Any]]:
        repos: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = await self._get(
                f"/users/{self._owner}/repos",
                params={"type": "owner", "per_page": 100, "page": page, "sort": "pushed"},
            )
            repos.extend(batch)
            if len(batch) < 100:
                return repos
            page += 1

    async def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        response = await self._request("GET", path, params=params)
        return response.json()

    async def _graphql(self, query: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        body = (await self._request("POST", "/graphql", json={"query": query, "variables": variables})).json()
        if body.get("errors"):
            logger.warning("GitHub GraphQL errors", extra={"errors": body["errors"]})
            raise GitHubError(f"GitHub could not answer: {body['errors'][0].get('message', 'unknown error')}")
        data: dict[str, Any] = body.get("data") or {}
        return data

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        if self._http is None:
            raise GitHubError("the statistics server is not connected")
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            logger.warning("GitHub request failed", extra={"path": path, "error": repr(exc)})
            raise GitHubError("GitHub could not be reached") from exc
        if response.status_code == 404:
            raise GitHubError(f"GitHub has nothing at {path}")
        if response.status_code in (403, 429):
            raise GitHubError("GitHub's rate limit for this server is used up; try again later")
        if response.is_error:
            raise GitHubError(f"GitHub answered {response.status_code}")
        return response


def _last_push(repo: Mapping[str, Any]) -> str:
    return str(repo.get("pushed_at") or "")


def _text(text: str, *, is_error: bool = False) -> mcp_types.CallToolResult:
    return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=text)], is_error=is_error)
