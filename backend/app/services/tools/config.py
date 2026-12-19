"""
Which optional tool servers to run, read from `tool-servers.json`.

Two kinds, in two sections. `remote` servers are reached over the network — a
URL, headers, a policy. `in_process` servers run inside this process and are
named from a fixed list (`in_process.py`); each has `enabled`, so one is
switched on or off by flipping a boolean rather than deleting its entry. The
CV's own server is in neither: it is not optional.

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
from app.common.models.token import GRANT_KINDS
from app.common.parsing import parse_float, parse_int
from app.services.tools.connection import ConnectionSettings
from app.services.tools.in_process import IN_PROCESS_SERVERS
from app.services.tools.policy import ToolPolicy
from app.services.tools.provider import DEFAULT_PROGRESS_CODE, PROGRESS_CODES

_ENV_REFERENCE = re.compile(r"\$\{([A-Z0-9_]+)\}")
_SERVER_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_SECTIONS = {"remote", "in_process", "budget"}
_BUDGET_KEYS = {"tool_results_chars", "trim_to_fraction"}
_SERVER_KEYS = {
    "transport", "url", "headers", "progress_code", "instructions", "policy", "connection", "result_notes",
}
_IN_PROCESS_KEYS = {"enabled", "progress_code", "instructions", "options", "policy", "connection", "result_notes"}
_CONNECTION_KEYS = {"connect_timeout_seconds", "call_timeout_seconds", "retry_seconds", "retry_max_seconds"}
_POLICY_KEYS = {
    "allowed_tools",
    "allowed_arguments",
    "search_owners",
    "refused_query_patterns",
    "argument_patterns",
    "max_result_chars",
}
_TRANSPORTS = {"streamable-http"}


class ToolServerConfigError(ValueError):
    """The tool-server file says something this application cannot act on."""


class _MissingVariable(Exception):
    """A `${VAR}` the environment does not set. Skips the server, not startup."""

    def __init__(self, variable: str) -> None:
        super().__init__(variable)
        self.variable = variable


@dataclass(frozen=True, slots=True)
class RemoteServerConfig:
    """One remote server, with its `${VAR}`s already filled in."""

    name: str
    url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    policy: ToolPolicy = field(default_factory=ToolPolicy)
    progress_code: str = DEFAULT_PROGRESS_CODE
    instructions: str = ""
    connection: ConnectionSettings = field(default_factory=ConnectionSettings)
    result_notes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InProcessServerConfig:
    """One in-process server that is switched on, with its options filled in."""

    name: str
    options: Mapping[str, Any] = field(default_factory=dict)
    policy: ToolPolicy = field(default_factory=ToolPolicy)
    progress_code: str = DEFAULT_PROGRESS_CODE
    instructions: str = ""
    connection: ConnectionSettings = field(default_factory=ConnectionSettings)
    result_notes: Mapping[str, str] = field(default_factory=dict)


DEFAULT_TRIM_TO_FRACTION = 0.5


def _default_tool_results_chars() -> Mapping[str, int]:
    return {"link": 40_000}


@dataclass(frozen=True, slots=True)
class ToolResultsBudget:
    """
    How many characters of tool results the model has already read go back to
    it on each call (services/chat/budget.py), by the kind of grant asking.

    Per kind because the kinds cost different people: a link is issued to a
    hirer someone chose, a trial is opened by any stranger, and a trial's
    conversation is a few questions long anyway. `link` is the default, and a
    kind without its own number gets it.
    """

    tool_results_chars: Mapping[str, int] = field(default_factory=_default_tool_results_chars)
    # Over the budget, trim to this share of it rather than to just under it,
    # so the rewrite that costs a prompt-cache miss happens rarely.
    trim_to_fraction: float = DEFAULT_TRIM_TO_FRACTION

    def for_grant(self, kind: str) -> int:
        return self.tool_results_chars.get(kind, self.tool_results_chars["link"])


@dataclass(frozen=True, slots=True)
class ToolServersConfig:
    """The optional servers to start, those switched on whose variables are set, and the budget."""

    remote: tuple[RemoteServerConfig, ...] = ()
    in_process: tuple[InProcessServerConfig, ...] = ()
    budget: ToolResultsBudget = field(default_factory=ToolResultsBudget)


async def load_tool_servers(path: Path, environ: Mapping[str, str]) -> ToolServersConfig:
    """Every server the file declares that is switched on and whose variables the environment has."""
    try:
        async with aiofiles.open(path) as f:
            raw = await f.read()
    except FileNotFoundError:
        raise ToolServerConfigError(f"tool-server file not found at {path}")
    try:
        document = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ToolServerConfigError(f"{path} is not valid JSON: {exc}")

    document = _require_mapping(document, "the file")
    _reject_unknown_keys(document, _SECTIONS, "the file")

    remote: list[RemoteServerConfig] = []
    for name, entry in _require_mapping(document.get("remote", {}), "'remote'").items():
        try:
            remote.append(parse_server(name, entry, environ))
        except _MissingVariable as missing:
            _log_skipped(name, missing)

    in_process: list[InProcessServerConfig] = []
    for name, entry in _require_mapping(document.get("in_process", {}), "'in_process'").items():
        try:
            server = parse_in_process_server(name, entry, environ)
        except _MissingVariable as missing:
            _log_skipped(name, missing)
            continue
        if server is None:
            logger.info("Tool server switched off", extra={"server": name})
        else:
            in_process.append(server)

    return ToolServersConfig(
        remote=tuple(remote),
        in_process=tuple(in_process),
        budget=_checked_against_caps(parse_budget(document.get("budget", {}), environ), document),
    )


def _checked_against_caps(budget: ToolResultsBudget, document: Mapping[str, Any]) -> ToolResultsBudget:
    """
    The budget, if every kind's is at least the largest single result a server
    may return — or a refusal.

    Smaller, and one result fetched in a turn could not stay in it: the model
    would fetch, lose and fetch again. Checked against every server the file
    declares, switched on or not, so CI catches it as well as a deploy.
    """
    largest = max(_declared_result_caps(document), default=0)
    for kind, chars in budget.tool_results_chars.items():
        if chars < largest:
            raise ToolServerConfigError(
                f"'budget.tool_results_chars.{kind}' is {chars}, less than the {largest} characters "
                "one server's result may be (its policy's max_result_chars)"
            )
    return budget


def _declared_result_caps(document: Mapping[str, Any]) -> list[int]:
    caps: list[int] = []
    for section in ("remote", "in_process"):
        for entry in (document.get(section) or {}).values():
            cap = ((entry or {}).get("policy") or {}).get("max_result_chars")
            if isinstance(cap, int) and not isinstance(cap, bool):
                caps.append(cap)
    return caps


def parse_budget(raw: Any, environ: Mapping[str, str]) -> ToolResultsBudget:
    """
    The `budget` section, or the defaults where it says nothing.

    Not a server, so a `${VAR}` it needs and cannot find stops startup rather
    than switching anything off: there is no "off" for a budget.
    """
    section = _require_mapping(raw, "'budget'")
    _reject_unknown_keys(section, _BUDGET_KEYS, "'budget'")
    try:
        section = _fill(section, environ)
    except _MissingVariable as missing:
        raise ToolServerConfigError(f"'budget' needs {missing.variable}, which is not set")

    by_kind = dict(_default_tool_results_chars())
    chars = _require_mapping(section.get("tool_results_chars", {}), "'budget.tool_results_chars'")
    unknown = set(chars) - set(GRANT_KINDS)
    if unknown:
        raise ToolServerConfigError(
            f"'budget.tool_results_chars': unknown kinds {', '.join(sorted(unknown))}; "
            f"the kinds of grant are {', '.join(GRANT_KINDS)}"
        )
    for kind, value in chars.items():
        try:
            by_kind[kind] = parse_int(f"budget.tool_results_chars.{kind}", value, minimum=0)
        except ValueError as exc:
            raise ToolServerConfigError(str(exc))
    fraction = DEFAULT_TRIM_TO_FRACTION
    if "trim_to_fraction" in section:
        try:
            fraction = parse_float("budget.trim_to_fraction", section["trim_to_fraction"], above=0)
        except ValueError as exc:
            raise ToolServerConfigError(str(exc))
        if fraction > 1:
            raise ToolServerConfigError("'budget.trim_to_fraction' is a share of the budget: at most 1")
    return ToolResultsBudget(tool_results_chars=by_kind, trim_to_fraction=fraction)


def parse_server(name: str, entry: Any, environ: Mapping[str, str]) -> RemoteServerConfig:
    """
    One server's entry, validated, with `${VAR}` filled from `environ`.

    Validated before it is filled, and whether or not its variables are set.
    Filling first meant a server switched off for want of a token was skipped
    before anything looked at it — so a typo in the committed file passed
    every dev run and CI, where no token is set, and failed the first deploy
    that had one.
    """
    _build_server(name, entry)
    return _build_server(name, _fill(entry, environ))


def parse_in_process_server(name: str, entry: Any, environ: Mapping[str, str]) -> InProcessServerConfig | None:
    """
    One in-process server's entry, validated, or None when it is switched off.

    Validated even when switched off, for the same reason a remote entry is
    validated before its variables: a mistake should fail where it is made, not
    on the day somebody switches the server on.
    """
    _build_in_process_server(name, entry)
    if not entry["enabled"]:
        return None
    return _build_in_process_server(name, _fill(entry, environ))


def _build_server(name: str, entry: Any) -> RemoteServerConfig:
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

    headers = _require_mapping(entry.get("headers", {}), f"{where} headers")
    return RemoteServerConfig(
        name=name,
        url=entry["url"],
        headers={key: _require_str(value, f"{where} header {key}") for key, value in headers.items()},
        policy=_parse_policy(entry.get("policy", {}), where),
        progress_code=_progress_code(entry, where),
        instructions=_require_str(entry.get("instructions", ""), f"{where} instructions"),
        connection=_parse_connection(entry.get("connection", {}), where),
        result_notes=_parse_result_notes(entry.get("result_notes", {}), where),
    )


def _build_in_process_server(name: str, entry: Any) -> InProcessServerConfig:
    where = f"in-process server '{name}'"
    kind = IN_PROCESS_SERVERS.get(name)
    if kind is None:
        raise ToolServerConfigError(
            f"{where}: not one this application has; the in-process servers are "
            f"{', '.join(sorted(IN_PROCESS_SERVERS))}"
        )
    entry = _require_mapping(entry, where)
    _reject_unknown_keys(entry, _IN_PROCESS_KEYS, where)
    if not isinstance(entry.get("enabled"), bool):
        raise ToolServerConfigError(f"{where}: 'enabled' is required, true or false")

    options = _require_mapping(entry.get("options", {}), f"{where} options")
    try:
        kind.settings(options)
    except ValueError as exc:
        raise ToolServerConfigError(f"{where} options: {exc}")
    return InProcessServerConfig(
        name=name,
        options=dict(options),
        policy=_parse_policy(entry.get("policy", {}), where),
        progress_code=_progress_code(entry, where),
        instructions=_require_str(entry.get("instructions", ""), f"{where} instructions"),
        connection=_parse_connection(entry.get("connection", {}), where),
        result_notes=_parse_result_notes(entry.get("result_notes", {}), where),
    )


def _parse_result_notes(raw: Any, where: str) -> Mapping[str, str]:
    """A tool's name, as the server names it, and the note its successful results carry."""
    notes = _require_mapping(raw, f"{where} result_notes")
    return {tool: _require_str(note, f"{where} result_notes.{tool}") for tool, note in notes.items()}


def _parse_connection(raw: Any, where: str) -> ConnectionSettings:
    """How patient to be with the server; anything left out keeps its default."""
    connection = _require_mapping(raw, f"{where} connection")
    _reject_unknown_keys(connection, _CONNECTION_KEYS, f"{where} connection")
    try:
        settings = ConnectionSettings(
            **{name: parse_float(name, value, above=0) for name, value in connection.items()}
        )
    except ValueError as exc:
        raise ToolServerConfigError(f"{where} connection: {exc}")
    if settings.retry_max_seconds < settings.retry_seconds:
        raise ToolServerConfigError(f"{where} connection: 'retry_max_seconds' is less than 'retry_seconds'")
    return settings


def _progress_code(entry: Mapping[str, Any], where: str) -> str:
    progress_code = entry.get("progress_code", DEFAULT_PROGRESS_CODE)
    if progress_code not in PROGRESS_CODES:
        raise ToolServerConfigError(
            f"{where}: 'progress_code' must be one the frontend has words for: "
            f"{', '.join(sorted(PROGRESS_CODES))}"
        )
    return str(progress_code)


def _log_skipped(name: str, missing: "_MissingVariable") -> None:
    logger.warning(
        "Tool server skipped: a variable it needs is not set",
        extra={"server": name, "variable": missing.variable},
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
        refused_query_patterns=tuple(
            _compile(pattern, f"{where} refused_query_patterns")
            for pattern in _require_str_list(policy.get("refused_query_patterns", []), f"{where} refused_query_patterns")
        ),
        argument_patterns={
            name: _compile(_require_str(pattern, f"{where} argument_patterns.{name}"), f"{where} argument_patterns")
            for name, pattern in _require_mapping(
                policy.get("argument_patterns", {}), f"{where} argument_patterns"
            ).items()
        },
        max_result_chars=limit,
    )


def _compile(pattern: str, where: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as exc:
        raise ToolServerConfigError(f"{where}: '{pattern}' is not a valid pattern: {exc}")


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
