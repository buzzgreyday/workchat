"""
Which remote tool servers to connect to, read from `tool-servers.json`.

A file rather than a set of environment variables per server, because a server
is a structured thing — a URL, headers, a policy with lists in it — and more of
them are expected. Secrets stay in the environment: a value may say
`${GITHUB_MCP_TOKEN}`, and the file itself is committed with none in it.

Nothing about whose server it is is written in the file either. Any string in a
server's entry may say `${VAR}` — the owner whose repositories GitHub may read
is `${GITHUB_OWNER}` — so a fork configures itself in `.env` and never edits a
committed file to stop reading someone else's code.

Two kinds of wrong are treated differently. A file that does not parse, or names
a key nobody reads, stops startup — the same reasoning as a misspelt reasoning
effort in `common/config.py`: a mistake in a committed file should fail the
deploy, not quietly run without the server it describes. A server needing a
variable that is unset is skipped with a warning instead, because that is how a
server is switched off: GitHub is configured in the file and off until its
token and owner exist.

Read asynchronously, in the lifespan, rather than in `Settings.from_env`: the
settings name the file, and the tool package reads what it says.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiofiles

from app.common.logging.logging import logger
from app.services.tools.policy import ToolPolicy
from app.services.tools.provider import DEFAULT_PROGRESS_CODE, PROGRESS_CODES

_ENV_REFERENCE = re.compile(r"\$\{([A-Z0-9_]+)\}")
_SERVER_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_SERVER_KEYS = {"transport", "url", "headers", "progress_code", "instructions", "policy"}
_POLICY_KEYS = {"allowed_tools", "allowed_arguments", "search_owners", "max_result_chars"}
_TRANSPORTS = {"streamable-http"}


class ToolServerConfigError(ValueError):
    """The tool-server file says something this application cannot act on."""


class _MissingVariable(Exception):
    """A `${VAR}` the environment does not set. Skips the server, not startup."""

    def __init__(self, variable: str) -> None:
        super().__init__(variable)
        self.variable = variable


@dataclass(frozen=True, slots=True)
class ToolServerConfig:
    """One remote server, with its `${VAR}`s already filled in."""

    name: str
    url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    policy: ToolPolicy = field(default_factory=ToolPolicy)
    progress_code: str = DEFAULT_PROGRESS_CODE
    instructions: str = ""


async def load_tool_servers(path: Path, environ: Mapping[str, str]) -> tuple[ToolServerConfig, ...]:
    """Every server the file declares whose variables the environment has."""
    try:
        async with aiofiles.open(path) as f:
            raw = await f.read()
    except FileNotFoundError:
        raise ToolServerConfigError(f"tool-server file not found at {path}")
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ToolServerConfigError(f"{path} is not valid JSON: {exc}")

    servers = _require_mapping(document, "the file").get("servers", {})
    loaded: list[ToolServerConfig] = []
    for name, entry in _require_mapping(servers, "'servers'").items():
        try:
            loaded.append(parse_server(name, entry, environ))
        except _MissingVariable as missing:
            logger.warning(
                "Tool server skipped: a variable it needs is not set",
                extra={"server": name, "variable": missing.variable},
            )
    return tuple(loaded)


def parse_server(name: str, entry: Any, environ: Mapping[str, str]) -> ToolServerConfig:
    """
    One server's entry, validated, with `${VAR}` filled from `environ`.

    Validated before it is filled, and whether or not its variables are set.
    Filling first meant a server switched off for want of a token was skipped
    before anything looked at it — so a typo in the committed file passed
    every dev run and CI, where no token is set, and failed the first deploy
    that had one.
    """
    _build_server(name, entry)
    for variable in _ENV_REFERENCE.findall(json.dumps(entry)):
        if not environ.get(variable):
            raise _MissingVariable(variable)
    return _build_server(name, _fill(entry, environ))


def _build_server(name: str, entry: Any) -> ToolServerConfig:
    where = f"server '{name}'"
    if not _SERVER_NAME.match(name):
        raise ToolServerConfigError(f"{where}: a name is lowercase letters, digits and underscores")
    entry = _require_mapping(entry, where)
    _reject_unknown_keys(entry, _SERVER_KEYS, where)

    transport = entry.get("transport", "streamable-http")
    if transport not in _TRANSPORTS:
        raise ToolServerConfigError(f"{where}: transport must be one of {', '.join(sorted(_TRANSPORTS))}")
    if not isinstance(entry.get("url"), str):
        raise ToolServerConfigError(f"{where}: 'url' is required")

    progress_code = entry.get("progress_code", DEFAULT_PROGRESS_CODE)
    if progress_code not in PROGRESS_CODES:
        raise ToolServerConfigError(
            f"{where}: 'progress_code' must be one the frontend has words for: "
            f"{', '.join(sorted(PROGRESS_CODES))}"
        )

    headers = _require_mapping(entry.get("headers", {}), f"{where} headers")
    return ToolServerConfig(
        name=name,
        url=entry["url"],
        headers={key: _require_str(value, f"{where} header {key}") for key, value in headers.items()},
        policy=_parse_policy(entry.get("policy", {}), where),
        progress_code=progress_code,
        instructions=_require_str(entry.get("instructions", ""), f"{where} instructions"),
    )


def _parse_policy(raw: Any, where: str) -> ToolPolicy:
    policy = _require_mapping(raw, f"{where} policy")
    _reject_unknown_keys(policy, _POLICY_KEYS, f"{where} policy")

    tools = policy.get("allowed_tools")
    arguments = _require_mapping(policy.get("allowed_arguments", {}), f"{where} allowed_arguments")
    limit = policy.get("max_result_chars")
    if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0):
        raise ToolServerConfigError(f"{where}: 'max_result_chars' is a positive whole number")

    return ToolPolicy(
        allowed_tools=None if tools is None else frozenset(_require_str_list(tools, f"{where} allowed_tools")),
        allowed_arguments={
            name: frozenset(value.lower() for value in _require_str_list(values, f"{where} allowed_arguments.{name}"))
            for name, values in arguments.items()
        },
        search_owners=tuple(_require_str_list(policy.get("search_owners", []), f"{where} search_owners")),
        max_result_chars=limit,
    )


def _fill(value: Any, environ: Mapping[str, str]) -> Any:
    """`value` with every `${VAR}` in every string replaced from `environ`."""
    if isinstance(value, str):
        return _fill_string(value, environ)
    if isinstance(value, list):
        return [_fill(item, environ) for item in value]
    if isinstance(value, dict):
        return {key: _fill(item, environ) for key, item in value.items()}
    return value


def _fill_string(value: str, environ: Mapping[str, str]) -> str:
    for variable in _ENV_REFERENCE.findall(value):
        setting = environ.get(variable)
        if not setting:
            raise _MissingVariable(variable)
        value = value.replace(f"${{{variable}}}", setting)
    return value


def _reject_unknown_keys(entry: Mapping[str, Any], known: set[str], where: str) -> None:
    unknown = set(entry) - known
    if unknown:
        raise ToolServerConfigError(f"{where}: unknown keys {', '.join(sorted(unknown))}")


def _require_mapping(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ToolServerConfigError(f"{where} must be a JSON object")
    return value


def _require_str(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise ToolServerConfigError(f"{where} must be a string")
    return value


def _require_str_list(value: Any, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ToolServerConfigError(f"{where} must be a list of strings")
    return value
