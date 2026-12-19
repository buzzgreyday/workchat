"""
Tool names written in prose, checked against the tools on offer.

The system prompt is not in the repository, so a tool renamed in code stays
under its old name there until someone edits the server's copy by hand — and
the model, told to call a tool that does not exist, quietly reaches for the
wrong one. The prompt is meant to name no tools at all (how to use them travels
with them, as each server's instructions), so any name it does contain is worth
a look.

A warning, not a refusal to start: the prompt is prose its owner writes, and a
word that merely looks like a tool name must not take the chat down. "Looks
like" is snake_case — two or more lowercase words joined by underscores — which
plain English never produces. A name under the prefix of a configured server
that has not connected yet is let through: its tools are not known, not absent.
"""

import re
from collections.abc import Iterable

_TOOL_LIKE = re.compile(r"(?<![\w$])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w])")


def unknown_tool_mentions(text: str, offered: Iterable[str], pending_prefixes: Iterable[str] = ()) -> list[str]:
    """Each tool-like name in `text` that is not offered and not under a pending server's prefix, in order."""
    known = set(offered)
    prefixes = tuple(pending_prefixes)
    unknown: list[str] = []
    for match in _TOOL_LIKE.finditer(text):
        name = match.group()
        if name in known or name in unknown or (prefixes and name.startswith(prefixes)):
            continue
        unknown.append(name)
    return unknown
