"""
The limits one tool server is held to, enforced on this side of the wire.

Pure on purpose: a policy is checked with nothing but a dict, so every rule can
be tested without a server, a session or a network. Every value in it comes from
`tool-servers.json`; nothing here knows which server it guards.

It is not the security boundary — a read-only token scoped to public
repositories is. What it does is keep the model on the subject a hirer is
asking about, and bound what a single call can cost: a whole file read back on
every later turn of a conversation is paid for each time.

**Search queries are limited by refusing syntax, not by reading it.** An earlier
version parsed a query to decide whether it stayed within the owner, and each
fix met a new way round it: `-user:owner`, then `NOT (user:owner)`, then
`user:owner OR anything`. A query language has more ways to say "everyone else"
than a parser here can anticipate. So the policy refuses the operators that
change what a query covers — which ones is configuration, as patterns — and
whatever is left is plain words with the owner's qualifier added.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# Search qualifiers that name whose repositories a query covers. `repo:` names
# an owner too, as the part before the slash. A qualifier counts only as a word
# of its own, at the start or after whitespace.
_SCOPE_QUALIFIER = re.compile(r"(?i)(?:^|(?<=\s))(user|org|repo):(\S+)")
# The same qualifiers anywhere at all — stuck to a quote, a comma, a word. One
# found here but not above is ambiguous: a phrase to search for, or a qualifier
# GitHub's tokenizer will read as one. It is refused rather than guessed at.
_ANY_SCOPE_QUALIFIER = re.compile(r"(?i)(user|org|repo):")


class PolicyViolation(Exception):
    """A call the policy refuses. The message is written for the model to read."""


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    """
    `allowed_tools`: the server's tools this application offers, or None for
    all of them. A server adding a tool does not widen what the model can do.

    `allowed_arguments`: an argument name, and the values it may take. Compared
    without case, because GitHub owner and repository names are. A tool that
    takes the argument must be given it: an omitted owner would otherwise
    default to whatever the server chose.

    `search_owners`: whose repositories a free-text `query` may search. A query
    naming anyone else is refused, and a query naming no one is scoped to these.

    `refused_query_patterns`: syntax a `query` may not contain — the operators
    that could widen it beyond `search_owners`.

    `argument_patterns`: an argument name, and the whole of what its value may
    be. For GitHub, a `repo` or `path` with `..` in it resolves to somebody
    else's repository on the server's side, past the owner check here.

    `max_result_chars`: the longest result handed to the model.
    """

    allowed_tools: frozenset[str] | None = None
    allowed_arguments: Mapping[str, frozenset[str]] = field(default_factory=dict)
    search_owners: tuple[str, ...] = ()
    refused_query_patterns: tuple[re.Pattern[str], ...] = ()
    argument_patterns: Mapping[str, re.Pattern[str]] = field(default_factory=dict)
    max_result_chars: int | None = None

    def permits_tool(self, name: str) -> bool:
        return self.allowed_tools is None or name in self.allowed_tools

    @property
    def guarded_arguments(self) -> frozenset[str]:
        """The argument names this policy reads. None, for a policy without limits."""
        guarded = set(self.allowed_arguments)
        if self.search_owners:
            guarded.add("query")
        return frozenset(guarded)

    def can_hold(self, input_schema: Mapping[str, Any]) -> bool:
        """
        Whether this policy has anything to check on a tool with this schema.

        The limits key on argument names. A tool that takes none of them — a
        search whose query is called `q`, say — would pass through unchecked,
        so a policy with limits does not offer it at all. Checked when a server
        is connected, so a server renaming an argument loses the tool rather
        than its limit.
        """
        if not self.guarded_arguments:
            return True
        return bool(self.guarded_arguments & accepted_arguments(input_schema))

    def check(self, arguments: dict[str, Any], accepted: frozenset[str]) -> dict[str, Any]:
        """
        The arguments to send, or a PolicyViolation saying why not.

        `accepted` is the argument names the tool takes, from its schema: an
        allowed argument the tool takes is required, whether or not the
        server's schema says so.
        """
        for name, allowed in self.allowed_arguments.items():
            if name not in accepted:
                continue
            if name not in arguments:
                raise PolicyViolation(f"'{name}' is required. It may be: {', '.join(sorted(allowed))}.")
            if str(arguments[name]).lower() not in allowed:
                raise PolicyViolation(
                    f"'{arguments[name]}' is not available for '{name}'. "
                    f"Only these are: {', '.join(sorted(allowed))}."
                )
        for name, pattern in self.argument_patterns.items():
            if name in arguments and not pattern.fullmatch(str(arguments[name])):
                raise PolicyViolation(f"'{arguments[name]}' is not a valid '{name}'.")
        if self.search_owners and "query" in arguments:
            # Scoping reads text. Anything else — a list, a number — would go
            # out unscoped for the server to make of it what it will.
            if not isinstance(arguments["query"], str):
                raise PolicyViolation("'query' must be text.")
            return {**arguments, "query": self._scope_query(arguments["query"])}
        return arguments

    def trim(self, text: str) -> str:
        """The result, cut to `max_result_chars` and saying so when it was."""
        if self.max_result_chars is None or len(text) <= self.max_result_chars:
            return text
        return (
            text[: self.max_result_chars]
            + f"\n\n[Truncated: the result was {len(text)} characters and only the first "
            f"{self.max_result_chars} are shown. Ask for a narrower path or a smaller page.]"
        )

    def _scope_query(self, query: str) -> str:
        if any(pattern.search(query) for pattern in self.refused_query_patterns):
            raise PolicyViolation(
                "That search syntax is not available: search with plain words and, if needed, "
                f"a qualifier naming one of these owners: {', '.join(self.search_owners)}."
            )
        qualifiers = _SCOPE_QUALIFIER.findall(query)
        if len(qualifiers) != len(_ANY_SCOPE_QUALIFIER.findall(query)):
            raise PolicyViolation(
                "A user:, org: or repo: qualifier must stand on its own, separated by spaces."
            )
        allowed = {owner.lower() for owner in self.search_owners}
        named = [_owner_of(kind, value) for kind, value in qualifiers]
        outside = [owner for owner in named if owner.lower() not in allowed]
        if outside:
            raise PolicyViolation(
                f"Searching {', '.join(outside)} is not available. "
                f"Only these owners can be searched: {', '.join(self.search_owners)}."
            )
        if named:
            return query
        return " ".join([query, *(f"user:{owner}" for owner in self.search_owners)])


def accepted_arguments(input_schema: Mapping[str, Any]) -> frozenset[str]:
    """The argument names a tool's JSON schema declares."""
    properties = input_schema.get("properties")
    return frozenset(properties) if isinstance(properties, Mapping) else frozenset()


def _owner_of(kind: str, value: str) -> str:
    return value.split("/", 1)[0] if kind.lower() == "repo" else value
