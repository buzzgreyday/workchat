"""
The optional servers that run inside this process, by the name config uses.

Each can be switched on or off in `tool-servers.json` under `in_process`. The
CV's own server is deliberately not here: the chat has nothing to say without
it, so it is wired in `assembly.py` and no configuration can name it, let alone
switch it off.

A kind is two steps, kept apart so the configuration can be checked without
building anything: `settings` turns an entry's `options` into the server's own
settings — raising ValueError on a mistake — and `build` makes the server from
them. The config loader runs the first for every entry, switched on or not; the
assembly runs both for the ones switched on. Neither knows what options any
server takes: that is each server's business.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from mcp.server import Server

from app.services.tools.github_stats import GitHubStatsServer, GitHubStatsSettings


@dataclass(frozen=True, slots=True)
class InProcessServerKind:
    settings: Callable[[Mapping[str, Any]], Any]
    build: Callable[[Any], Server[Any]]

    def server_from(self, options: Mapping[str, Any]) -> Server[Any]:
        return self.build(self.settings(options))


IN_PROCESS_SERVERS: Mapping[str, InProcessServerKind] = {
    "github_stats": InProcessServerKind(settings=GitHubStatsSettings.from_options, build=GitHubStatsServer.build),
}
