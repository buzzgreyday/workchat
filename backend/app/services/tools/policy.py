"""
The limits one tool server is held to, enforced on this side of the wire.

Pure on purpose: a policy is checked with nothing but a dict, so every rule can
be tested without a server, a session or a network.

It is not the security boundary — a read-only token scoped to public
repositories is. What it does is keep the model on the subject a hirer is
asking about, and bound what a single call can cost: a whole file read back on
every later turn of a conversation is paid for each time.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# Search qualifiers that name whose repositories a query covers. `repo:` names
# an owner too, as the part before the slash. The negation in front, `-` or
# `NOT`, is captured: `-user:owner` names the owner in order to search
# everyone else.
_SCOPE_QUALIFIER = re.compile(r"(?i)(?:^|(?<=[\s(]))(-|NOT\s+)?(user|org|repo):([^\s)]+)")


class PolicyViolation(Exception):
    """A call the policy refuses. The message is written for the model to read."""


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    """
    `allowed_tools`: the server's tools this application offers, or None for
    all of them. A server adding a tool does not widen what the model can do.

    `allowed_arguments`: an argument name, and the values it may take. Compared
    without case, because GitHub owner and repository names are.

    `search_owners`: whose repositories a free-text `query` may search. A query
    naming anyone else is refused, and a query naming no one is scoped to these.

    `max_result_chars`: the longest result handed to the model.
    """

    allowed_tools: frozenset[str] | None = None
    allowed_arguments: Mapping[str, frozenset[str]] = field(default_factory=dict)
    search_owners: tuple[str, ...] = ()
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
        properties = input_schema.get("properties")
        return isinstance(properties, Mapping) and bool(self.guarded_arguments & set(properties))

    def check(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """The arguments to send, or a PolicyViolation saying why not."""
        for name, allowed in self.allowed_arguments.items():
            if name in arguments and str(arguments[name]).lower() not in allowed:
                raise PolicyViolation(
                    f"'{arguments[name]}' is not available for '{name}'. "
                    f"Only these are: {', '.join(sorted(allowed))}."
                )
        if self.search_owners and isinstance(arguments.get("query"), str):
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
        allowed = {owner.lower() for owner in self.search_owners}
        qualifiers = _SCOPE_QUALIFIER.findall(query)
        if any(negation for negation, _, _ in qualifiers):
            raise PolicyViolation(
                "Excluding an owner from a search is not available, because it searches "
                f"everyone else. Only these owners can be searched: {', '.join(self.search_owners)}."
            )
        named = [_owner_of(kind, value) for _, kind, value in qualifiers]
        outside = [owner for owner in named if owner.lower() not in allowed]
        if outside:
            raise PolicyViolation(
                f"Searching {', '.join(outside)} is not available. "
                f"Only these owners can be searched: {', '.join(self.search_owners)}."
            )
        if named:
            return query
        return " ".join([query, *(f"user:{owner}" for owner in self.search_owners)])


def _owner_of(kind: str, value: str) -> str:
    return value.split("/", 1)[0] if kind.lower() == "repo" else value
