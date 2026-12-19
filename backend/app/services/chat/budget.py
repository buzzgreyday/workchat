"""
How much of earlier turns' tool output goes back to the model.

Every turn sends the whole conversation, and tool results are most of it: a
GitHub file is up to 20 000 characters, a few of them a turn, and each is resent
on every later call of every later turn. With nothing bounding the total, a
long, code-heavy conversation grows until a request is too large for the model
and the turn fails — something the CV's small results never caused.

So the results the model has already read get a budget — earlier turns', and
this turn's earlier rounds', since one question that reads three files a round
for five rounds is the same problem in a single turn. Over it, the oldest
results are replaced, oldest first, with a line saying which tool produced
them, until the rest fit. What is kept:

- every question and every reply, because they are the conversation, and the
  replies already say what the results were for;
- the tool call itself, so the history still pairs each call with a result,
  which the model's API requires;
- the newest results, which the next question is most likely about;
- every result the model has not read yet: the round just run is what the next
  call is for, so it goes in whole whatever its size.

The model can always call the tool again if it needs what was dropped. The
alternative — dropping whole old turns — would lose the replies too, and a
hirer's "as you said earlier" would point at nothing.

Applied by the turn loop before each model call (`turn.py`), never to the
history as the client sent it: the signature is over that, and fitting makes
new messages rather than changing it.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class ResultsBudget:
    """
    When to trim, and how far.

    Over `limit_chars`, the oldest results go until the rest fit
    `trim_to_chars`, which is lower. Trimming rewrites messages early in the
    conversation, and everything after a rewrite is billed again at full price
    because the model provider's prompt cache keys on the unchanged prefix — so
    trimming well below the limit makes it rare, rather than a rewrite on every
    round once a conversation is near the limit.
    """

    limit_chars: int
    trim_to_chars: int

    @classmethod
    def of(cls, limit_chars: int, trim_to_fraction: float) -> "ResultsBudget":
        return cls(limit_chars=limit_chars, trim_to_chars=int(limit_chars * trim_to_fraction))


def omitted_note(tool: str) -> str:
    return f"[An earlier result of {tool}, left out to keep the conversation short. Call it again if it is needed.]"


def fit_tool_results(history: Sequence[dict[str, Any]], budget: ResultsBudget) -> list[dict[str, Any]]:
    """
    `history` as it is while its tool results fit `budget.limit_chars`; over
    it, with the oldest replaced until the rest fit `budget.trim_to_chars`.

    Returns new message dicts where it changes one, so the history the client
    sent — and the signature over it — is left as it was.
    """
    sizes = [_tool_result_size(message) for message in history]
    if sum(sizes) <= budget.limit_chars:
        return list(history)
    excess = sum(sizes) - budget.trim_to_chars

    names = _tool_names_by_call_id(history)
    fitted: list[dict[str, Any]] = []
    for message, size in zip(history, sizes):
        note = omitted_note(names.get(message.get("tool_call_id"), "a tool"))
        # A result no longer than its note is kept: replacing it saves nothing.
        if excess > 0 and size > len(note):
            excess -= size - len(note)
            message = {**message, "content": note}
        fitted.append(message)
    return fitted


def _tool_result_size(message: dict[str, Any]) -> int:
    content = message.get("content")
    return len(content) if message.get("role") == "tool" and isinstance(content, str) else 0


def _tool_names_by_call_id(history: Sequence[dict[str, Any]]) -> dict[Any, str]:
    """Which tool each `tool_call_id` was, from the assistant messages that made the calls."""
    names: dict[Any, str] = {}
    for message in history:
        for call in message.get("tool_calls") or []:
            if isinstance(call, dict):
                names[call.get("id")] = str((call.get("function") or {}).get("name") or "a tool")
    return names
