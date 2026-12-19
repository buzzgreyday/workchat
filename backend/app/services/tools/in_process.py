"""
The optional servers that run inside this process, by the name config uses.

Each can be switched on or off in `tool-servers.json` under `in_process`. The
CV's own server is deliberately not here: the chat has nothing to say without
it, so it is wired in `assembly.py` and no configuration can name it, let alone
switch it off.

A kind says which options its entry must give — no more and no fewer, so a
misspelt option fails startup rather than leaving the server half-configured —
and how to build the server from them.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from mcp.server import Server

from app.services.tools.github_stats import GitHubStatsServer


@dataclass(frozen=True, slots=True)
class InProcessServerKind:
    options: frozenset[str]
    build: Callable[[Mapping[str, str]], Server[Any]]


IN_PROCESS_SERVERS: Mapping[str, InProcessServerKind] = {
    "github_stats": InProcessServerKind(options=frozenset({"owner", "token"}), build=GitHubStatsServer.build),
}
