"""
Statistics about the owner's public GitHub work, already counted.

GitHub's own MCP server reads files and lists commits; it does not add anything
up. A model asked "how much Python has he written" would have to total a list of
numbers itself, and models are unreliable at that. This server calls GitHub's
REST and GraphQL APIs and hands back the totals, so the model reports a figure
rather than computing one.

Three tools: the owner's repositories, the language breakdown across them or one
of them, and contributions over a year.

**Public work only, and every total is built from public parts.** GraphQL's
headline totals count every contribution the token can see, private ones
included if the token can see private repositories. So none of them is used:
each total is the sum of the per-repository figures for public repositories,
and a token with wider access than intended still discloses nothing private.

**The owner is fixed at build time.** No tool takes an owner, and the one
argument that names a repository is only ever looked up in the owner's own list
— never put into a request — so `x/../../someone-else/project`, or someone
else's name, has nothing to resolve to.

**One request per hundred repositories.** Languages come from one GraphQL query
per page of repositories rather than a REST request per repository, and the
answer is cached and shared by the all-repositories and one-repository forms.

Everything that is a choice rather than a fact — the owner, the token, the API
addresses, how long and how much is cached, the request timeout — comes in
through `GitHubStatsSettings` from `tool-servers.json`.
"""

import asyncio
import json
import re
import time
from collections import Counter, OrderedDict, defaultdict
from collections.abc import AsyncIterator, Hashable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import mcp_types
from mcp.server import Server, ServerRequestContext

from app.common.logging.logging import logger
from app.common.parsing import parse_float, parse_int

SERVER_NAME = "github_stats"
REPOSITORIES_TOOL = "repositories"
LANGUAGES_TOOL = "languages"
CONTRIBUTIONS_TOOL = "contributions"

# github.com's own addresses: the defaults, and what GitHub Enterprise replaces.
GITHUB_API_URL = "https://api.github.com"
GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"

# GraphQL's own ceiling on repositories per contribution list. A fact of the
# API, not a setting: reaching it means the breakdown may be missing some.
MAX_REPOSITORIES = 100
# What a repository name may be on GitHub. Anything else — a slash, a dot
# segment, a query string — is not a name and is refused before a path is built.
_REPOSITORY_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")

# What `_year_argument` makes of a year that is not one.
_NOT_A_YEAR = "not a year"

_LANGUAGES_QUERY = """
query($login: String!, $after: String) {
  repositoryOwner(login: $login) {
    repositories(first: 100, after: $after, ownerAffiliations: OWNER, privacy: PUBLIC) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        isFork
        languages(first: 100) { edges { size node { name } } }
      }
    }
  }
}
"""

_CONTRIBUTION_KINDS = {
    "commits": "commitContributionsByRepository",
    "pull_requests": "pullRequestContributionsByRepository",
    "issues": "issueContributionsByRepository",
    "reviews": "pullRequestReviewContributionsByRepository",
}

_CONTRIBUTIONS_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      startedAt
      endedAt
      commitContributionsByRepository(maxRepositories: %(max)d) {
        repository { nameWithOwner isPrivate }
        contributions(first: 100) {
          totalCount
          pageInfo { hasNextPage }
          nodes { occurredAt commitCount }
        }
      }
      pullRequestContributionsByRepository(maxRepositories: %(max)d) {
        repository { nameWithOwner isPrivate }
        contributions { totalCount }
      }
      issueContributionsByRepository(maxRepositories: %(max)d) {
        repository { nameWithOwner isPrivate }
        contributions { totalCount }
      }
      pullRequestReviewContributionsByRepository(maxRepositories: %(max)d) {
        repository { nameWithOwner isPrivate }
        contributions { totalCount }
      }
    }
  }
}
""" % {"max": MAX_REPOSITORIES}


@dataclass(frozen=True, slots=True)
class _RepositoryLanguages:
    name: str
    is_fork: bool
    languages: Mapping[str, int]


class GitHubError(Exception):
    """GitHub refused or failed a request. The message is fit for the model."""


@dataclass(frozen=True, slots=True)
class GitHubStatsSettings:
    """Everything this server is configured with, from its `options` entry."""

    owner: str
    token: str
    api_url: str = GITHUB_API_URL
    # Its own option rather than derived from api_url: on GitHub Enterprise
    # REST is at /api/v3 and GraphQL at /api/graphql, a sibling, not a child.
    # Changing api_url without it is refused (`from_options`), because the
    # default would send the Enterprise token to github.com.
    graphql_url: str = GITHUB_GRAPHQL_URL
    cache_seconds: int = 60 * 60
    cache_entries: int = 64
    request_timeout_seconds: float = 15.0

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> "GitHubStatsSettings":
        """
        The settings, or a ValueError saying which option is wrong.

        Called twice by the config loader: on the entry as written, switched on
        or not, so a mistake fails where it was made — and, for a server
        switched on, again once its `${VAR}`s are filled. On the first pass a
        value still saying `${VAR}` cannot be judged yet and is let through;
        the second pass judges what it became. A number may arrive as a string
        that way, so a numeric string counts as a number.
        """
        known = {f.name for f in fields(cls)}
        unknown = set(options) - known
        if unknown:
            raise ValueError(f"unknown options {', '.join(sorted(unknown))}; known are {', '.join(sorted(known))}")
        settings: dict[str, Any] = {}
        for required in ("owner", "token"):
            if not isinstance(options.get(required), str) or not options[required]:
                raise ValueError(f"'{required}' is required, as a string")
            settings[required] = options[required]
        for name, value in options.items():
            if name in settings or _unresolved(value):
                settings.setdefault(name, value)
            elif name in ("cache_seconds", "cache_entries"):
                settings[name] = parse_int(name, value, minimum=1)
            elif name == "request_timeout_seconds":
                settings[name] = parse_float(name, value, above=0)
            elif name in ("api_url", "graphql_url"):
                if not isinstance(value, str) or not value.startswith("https://"):
                    raise ValueError(f"'{name}' must be an https:// address")
                settings[name] = value.rstrip("/")
        if (
            "api_url" in settings
            and not _unresolved(settings["api_url"])
            and settings["api_url"] != GITHUB_API_URL
            and "graphql_url" not in settings
        ):
            raise ValueError(
                "'graphql_url' must be set when 'api_url' is: left at its default it is "
                "github.com's, and the token would be sent there"
            )
        return cls(**settings)


class GitHubStatsServer:
    """The owner's public GitHub numbers, as an MCP server."""

    def __init__(self, settings: GitHubStatsSettings, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._settings = settings
        self._transport = transport
        self._http: httpx2.AsyncClient | None = None
        self._results = _TtlCache(settings.cache_seconds, settings.cache_entries)
        # The owner's repository list backs two tools; it is fetched once per
        # cache period and shared, and the lock makes concurrent calls wait for
        # the one fetch rather than each paginating it again.
        self._repositories_cache = _TtlCache(settings.cache_seconds, 1)
        self._repositories_lock = asyncio.Lock()
        self._languages_cache = _TtlCache(settings.cache_seconds, 1)
        self._languages_lock = asyncio.Lock()
        self.server: Server[Any] = Server(
            SERVER_NAME,
            lifespan=self._lifespan,
            on_list_tools=self.list_tools,
            on_call_tool=self.call_tool,
        )

    @classmethod
    def build(cls, settings: GitHubStatsSettings) -> Server[Any]:
        return cls(settings).server

    @asynccontextmanager
    async def _lifespan(self, server: Server[Any]) -> AsyncIterator[None]:
        """One HTTP client for the life of the session, closed with it."""
        async with httpx2.AsyncClient(
            base_url=self._settings.api_url,
            transport=self._transport,
            timeout=self._settings.request_timeout_seconds,
            headers={
                "Authorization": f"Bearer {self._settings.token}",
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
                    input_schema={"type": "object", "properties": {"include_forks": {"type": "boolean"}}},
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
                        "and reviews, by repository, and commits by month. The last twelve months, or a "
                        "calendar year if one is given. Public contributions only."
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
        question = _question(params.name, dict(params.arguments or {}))
        if question is None:
            return _text(f"Unknown tool: {params.name}", is_error=True)
        cached = self._results.get(question)
        if cached is not None:
            return _text(cached)
        try:
            text = json.dumps(await self._answer(question), indent=2)
        except GitHubError as exc:
            return _text(f"Error: {exc}", is_error=True)
        self._results.put(question, text)
        return _text(text)

    async def _answer(self, question: tuple[Any, ...]) -> dict[str, Any]:
        tool, argument = question
        if tool == REPOSITORIES_TOOL:
            return await self._repositories(include_forks=argument)
        if tool == LANGUAGES_TOOL:
            return await self._languages(repo=argument)
        return await self._contributions(year=argument)

    # --- the tools -------------------------------------------------------------

    async def _repositories(self, include_forks: bool) -> dict[str, Any]:
        repos = [repo for repo in await self._own_repositories() if include_forks or not repo["fork"]]
        listed = [_describe_repository(repo) for repo in sorted(repos, key=_last_push, reverse=True)]
        return {
            "owner": self._settings.owner,
            "repository_count": len(listed),
            "total_stars": sum(repo["stars"] for repo in listed),
            "total_forks": sum(repo["forks"] for repo in listed),
            "main_languages": dict(Counter(repo["language"] for repo in listed if repo["language"]).most_common()),
            "repositories": listed,
            "note": "Public repositories only, most recently pushed first.",
        }

    async def _languages(self, repo: str) -> dict[str, Any]:
        by_repository = await self._languages_by_repository()
        if repo:
            chosen = [self._own_repository(repo, by_repository)]
        else:
            chosen = [entry for entry in by_repository.values() if not entry.is_fork]
        names = [entry.name for entry in chosen]
        totals: Counter[str] = Counter()
        for entry in chosen:
            totals.update(entry.languages)
        all_bytes = sum(totals.values())
        return {
            "owner": self._settings.owner,
            "scope": f"repository {names[0]}" if repo else f"{len(names)} public repositories (forks excluded)",
            "languages": [
                {"language": language, "bytes": count, "percent": round(100 * count / all_bytes, 1)}
                for language, count in totals.most_common()
            ],
            "note": "Shares of bytes of code, as GitHub measures them — not lines, and not time spent.",
        }

    async def _contributions(self, year: Any) -> dict[str, Any]:
        start, end = _year_window(year)
        data = await self._graphql(
            _CONTRIBUTIONS_QUERY,
            {"login": self._settings.owner, "from": start.isoformat(), "to": end.isoformat()},
        )
        user = data.get("user")
        if not user:
            # Contributions are a person's: an organisation has none to count.
            raise GitHubError(
                f"'{self._settings.owner}' is not a person's account, so it has no contributions to count"
            )
        collection = user["contributionsCollection"]

        by_kind = {kind: _public(collection[field]) for kind, field in _CONTRIBUTION_KINDS.items()}
        commits_by_month, months_complete = _commits_by_month(by_kind["commits"])
        truncated = any(len(collection[field]) >= MAX_REPOSITORIES for field in _CONTRIBUTION_KINDS.values())

        result: dict[str, Any] = {
            "owner": self._settings.owner,
            "from": collection["startedAt"][:10],
            "to": collection["endedAt"][:10],
        }
        for kind, entries in by_kind.items():
            result[kind] = sum(entry["contributions"]["totalCount"] for entry in entries)
        result["commits_by_repository"] = {
            entry["repository"]["nameWithOwner"]: entry["contributions"]["totalCount"] for entry in by_kind["commits"]
        }
        result["commits_by_month"] = commits_by_month
        result["note"] = _contributions_note(months_complete=months_complete, truncated=truncated)
        return result

    # --- GitHub ----------------------------------------------------------------

    async def _own_repositories(self) -> list[dict[str, Any]]:
        async with self._repositories_lock:
            cached: list[dict[str, Any]] | None = self._repositories_cache.get("repositories")
            if cached is None:
                cached = await self._fetch_own_repositories()
                self._repositories_cache.put("repositories", cached)
            return cached

    async def _fetch_own_repositories(self) -> list[dict[str, Any]]:
        repos: list[dict[str, Any]] = []
        page = 1
        while True:
            batch = await self._get(
                f"/users/{self._settings.owner}/repos",
                params={"type": "owner", "per_page": 100, "page": page, "sort": "pushed"},
            )
            repos.extend(batch)
            if len(batch) < 100:
                return repos
            page += 1

    def _own_repository(self, repo: str, by_repository: Mapping[str, "_RepositoryLanguages"]) -> "_RepositoryLanguages":
        """
        `repo` as one of the owner's public repositories, or a refusal.

        Looked up in the owner's own list, never put into a request: a name
        that is someone else's — or nobody's, or not a name — has nothing to
        resolve to.
        """
        if not _REPOSITORY_NAME.match(repo) or repo in {".", ".."}:
            raise GitHubError(f"'{repo}' is not a repository name")
        entry = by_repository.get(repo.lower())
        if entry is None:
            raise GitHubError(f"{self._settings.owner} has no public repository called '{repo}'")
        return entry

    async def _languages_by_repository(self) -> dict[str, "_RepositoryLanguages"]:
        """
        Every public repository's languages, by lower-cased name: one GraphQL
        request per hundred repositories, where REST needs one per repository.

        Cached and shared like the repository list, so the breakdown for all
        repositories and for one are answered from the same fetch.
        """
        async with self._languages_lock:
            cached: dict[str, _RepositoryLanguages] | None = self._languages_cache.get("languages")
            if cached is None:
                cached = await self._fetch_languages_by_repository()
                self._languages_cache.put("languages", cached)
            return cached

    async def _fetch_languages_by_repository(self) -> dict[str, "_RepositoryLanguages"]:
        found: dict[str, _RepositoryLanguages] = {}
        after: str | None = None
        while True:
            data = await self._graphql(_LANGUAGES_QUERY, {"login": self._settings.owner, "after": after})
            # repositoryOwner, not user: a person's account and an organisation
            # both have repositories, and the REST list the other tools use
            # answers for either.
            owner = data.get("repositoryOwner")
            if not owner:
                raise GitHubError(f"GitHub has no account '{self._settings.owner}'")
            repositories = owner["repositories"]
            for node in repositories["nodes"]:
                languages = {edge["node"]["name"]: edge["size"] for edge in node["languages"]["edges"]}
                found[node["name"].lower()] = _RepositoryLanguages(node["name"], node["isFork"], languages)
            if not repositories["pageInfo"]["hasNextPage"]:
                return found
            after = repositories["pageInfo"]["endCursor"]

    async def _get(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        response = await self._request("GET", path, params=params)
        return response.json()

    async def _graphql(self, query: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        response = await self._request(
            "POST", self._settings.graphql_url, json={"query": query, "variables": variables}
        )
        body = response.json()
        if body.get("errors"):
            logger.warning("GitHub GraphQL errors", extra={"errors": body["errors"]})
            raise GitHubError(f"GitHub could not answer: {body['errors'][0].get('message', 'unknown error')}")
        data: dict[str, Any] = body.get("data") or {}
        return data

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        if self._http is None:
            raise GitHubError("the statistics server is not connected")
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx2.HTTPError as exc:
            logger.warning("GitHub request failed", extra={"path": path, "error": repr(exc)})
            raise GitHubError("GitHub could not be reached") from exc
        if response.is_error:
            raise _refusal(response, path)
        return response


def _refusal(response: httpx2.Response, path: str) -> GitHubError:
    """
    What a failed response means, in words the model can pass on.

    A 403 is a rate limit only when GitHub says so — in its headers, or in the
    message of a secondary limit. Any other 403 is the token not being allowed,
    which no amount of waiting fixes, and is logged with GitHub's own reason.
    """
    message = _message(response)
    rate_limited = (
        response.status_code == 429
        or response.headers.get("x-ratelimit-remaining") == "0"
        or "rate limit" in message.lower()
    )
    if rate_limited:
        return GitHubError("GitHub's rate limit for this server is used up; try again later")
    logger.warning("GitHub refused a request", extra={"path": path, "status": response.status_code, "reason": message})
    if response.status_code == 404:
        return GitHubError(f"GitHub has nothing at {path}")
    if response.status_code in (401, 403):
        return GitHubError("GitHub refused access to this; the statistics are unavailable")
    return GitHubError(f"GitHub answered {response.status_code}")


def _message(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:200]
    return str(body.get("message", "")) if isinstance(body, dict) else ""


def _public(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [entry for entry in entries if not entry["repository"]["isPrivate"]]


def _commits_by_month(entries: list[dict[str, Any]]) -> tuple[dict[str, int], bool]:
    """Commits per month, and whether every active day was counted."""
    per_month: dict[str, int] = defaultdict(int)
    complete = True
    for entry in entries:
        contributions = entry["contributions"]
        complete = complete and not contributions["pageInfo"]["hasNextPage"]
        for day in contributions["nodes"]:
            per_month[day["occurredAt"][:7]] += day["commitCount"]
    return dict(sorted(per_month.items())), complete


def _contributions_note(*, months_complete: bool, truncated: bool) -> str:
    parts = ["Public contributions only."]
    if truncated:
        parts.append(
            f"GitHub lists at most {MAX_REPOSITORIES} repositories per kind of contribution and that "
            "limit was reached, so every figure may be an undercount."
        )
    elif not months_complete:
        parts.append(
            "Commits per month count at most 100 active days per repository, and some repositories "
            "had more, so the monthly figures undercount; the totals are exact."
        )
    return " ".join(parts)


def _year_window(year: Any) -> tuple[datetime, datetime]:
    now = datetime.now(UTC)
    if year is None:
        return now - timedelta(days=365), now
    if not isinstance(year, int) or not 2008 <= year <= now.year:
        raise GitHubError("year must be a calendar year between 2008 and this one")
    return datetime(year, 1, 1, tzinfo=UTC), min(datetime(year, 12, 31, 23, 59, 59, tzinfo=UTC), now)


def _describe_repository(repo: Mapping[str, Any]) -> dict[str, Any]:
    return {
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


def _last_push(repo: Mapping[str, Any]) -> str:
    return str(repo.get("pushed_at") or "")


class _TtlCache:
    """Values by key, each kept for `seconds`, at most `size` of them; the oldest go first."""

    def __init__(self, seconds: int, size: int) -> None:
        self._seconds = seconds
        self._size = size
        self._entries: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()

    def get(self, key: Hashable) -> Any | None:
        entry = self._entries.get(key)
        if entry is None or time.monotonic() - entry[0] >= self._seconds:
            return None
        return entry[1]

    def put(self, key: Hashable, value: Any) -> None:
        self._entries[key] = (time.monotonic(), value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._size:
            self._entries.popitem(last=False)


def _question(tool: str, arguments: Mapping[str, Any]) -> tuple[Any, ...] | None:
    """
    A call reduced to what its answer depends on, or None for an unknown tool.

    The cache is keyed on this rather than on the arguments as sent, so an
    argument no tool reads, or a different spelling of the same repository,
    cannot multiply entries. `include_forks` is true only when it is `true`
    itself: models send "false" as a string, and a non-empty string is truthy.
    """
    if tool == REPOSITORIES_TOOL:
        return (tool, arguments.get("include_forks") is True)
    if tool == LANGUAGES_TOOL:
        return (tool, str(arguments.get("repo") or "").strip().lower())
    if tool == CONTRIBUTIONS_TOOL:
        return (tool, _year_argument(arguments.get("year")))
    return None


def _unresolved(value: Any) -> bool:
    """A value that still says `${VAR}`: it cannot be judged until it is filled."""
    return isinstance(value, str) and "${" in value


def _year_argument(value: Any) -> int | str | None:
    """
    The `year` a call asked for: a number, None for the last twelve months, or
    the marker `_NOT_A_YEAR` for anything else — kept hashable for the cache,
    and refused, with a reason, by `_year_window`. Models send "2025" as often
    as 2025.
    """
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return _NOT_A_YEAR


def _text(text: str, *, is_error: bool = False) -> mcp_types.CallToolResult:
    return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=text)], is_error=is_error)
