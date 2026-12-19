"""
Which budget a turn runs under: the one for the kind of grant asking.

`answer()` is driven with no transcript store and `run_turn` stood in for, so
what is checked is the one decision made here — trial or link — and nothing
about the model, the tools or the database.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.common.config import get_settings
from app.common.models import ChatRequest, TokenContext, Usage
from app.services import chat
from app.services.chat.budget import ResultsBudget
from app.services.chat.events import TurnFinished
from app.services.tools import ToolResultsBudget

BUDGET = ToolResultsBudget(tool_results_chars={"link": 40_000, "trial": 15_000})


class RecordingTurn:
    """Stands in for `run_turn`: notes the budget it was given, then finishes."""

    def __init__(self) -> None:
        self.budgets: list[ResultsBudget | None] = []

    async def __call__(self, *args, tool_results_budget=None, **kwargs):
        self.budgets.append(tool_results_budget)
        yield TurnFinished(reply="ok", history=[], usage=Usage(used=1, remaining=1, max=2))


def token(kind: str) -> TokenContext:
    return TokenContext(
        sub="someone", jti="00000000-0000-0000-0000-000000000001", max_queries=2, used_queries=1,
        remaining_queries=1, expires_at=datetime.now(timezone.utc) + timedelta(days=1), kind=kind,
    )


@pytest.mark.parametrize(("kind", "expected"), [("link", 40_000), ("trial", 15_000)])
async def test_a_turn_runs_under_its_grant_s_budget(monkeypatch, kind, expected):
    turn = RecordingTurn()
    monkeypatch.setattr(chat, "run_turn", turn)
    events = chat.answer(
        request=ChatRequest(message="hi"),
        token=token(kind),
        client=None,
        tools=None,
        settings=get_settings(),
        tool_results_budget=BUDGET,
    )
    async for _ in events:
        pass
    assert turn.budgets == [ResultsBudget(limit_chars=expected, trim_to_chars=expected // 2)]
