"""
The turn loop, with no transport and no database.

This is what the split bought: the algorithm that decides when to call the
model, when to run a tool and when to stop can be exercised on its own. It used
to be reachable only by driving a full HTTP request.
"""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.config import MAX_TOOL_ROUNDS
from app.common.models import Usage
from app.services.chat.events import RoundFinished, TokenProduced, ToolInvoked, ToolStarted, TurnFinished
from app.services.chat.budget import ResultsBudget
from app.services.chat.turn import ChatModel, run_turn
from tests.conftest import stream_of

USAGE = Usage(used=1, remaining=4, max=5)
MODEL = ChatModel("test-model")
SEARCH_SCHEMA = {"type": "function", "function": {"name": "search_entry_index", "parameters": {"type": "object"}}}


class FakeTools:
    """Enough of ModelTools to run the loop, with no OpenAI, no server and no disk."""

    def __init__(self, schemas: list | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        # One tool by default, as a model that asks for tools has been offered:
        # with none, the call sends no tool options at all.
        self._schemas = [SEARCH_SCHEMA] if schemas is None else schemas

    def schemas(self):
        return self._schemas

    def progress_code(self, name: str) -> str:
        return "knowledge_lookup"

    async def run(self, name: str, arguments: str) -> str:
        self.calls.append((name, arguments))
        return '{"count": 1}'


def wants_tools():
    """A response asking for one tool call, delivered across chunks."""
    async def chunks():
        call = MagicMock(index=0, id="call_1", type="function")
        call.function = MagicMock(arguments='{"query": "x"}')
        call.function.name = "search_entry_index"
        yield MagicMock(
            choices=[MagicMock(delta=MagicMock(content=None, tool_calls=[call]), finish_reason=None)]
        )
        yield MagicMock(
            choices=[MagicMock(delta=MagicMock(content=None, tool_calls=None), finish_reason="tool_calls")]
        )

    return chunks()


async def collect(events):
    return [event async for event in events]


async def test_a_plain_reply_streams_then_finishes():
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=lambda **kw: stream_of("hi ", "there"))

    events = await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL))

    assert [e.text for e in events if isinstance(e, TokenProduced)] == ["hi ", "there"]
    finished = events[-1]
    assert isinstance(finished, TurnFinished)
    assert finished.reply == "hi there"
    assert finished.usage == USAGE


async def test_the_turn_carries_no_transport():
    """Not one event is bytes — encoding is somebody else's problem."""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=lambda **kw: stream_of("hi"))

    events = await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL))

    assert not any(isinstance(e, (bytes, str)) for e in events)


async def test_a_tool_call_runs_and_is_reported():
    tools = FakeTools()
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[wants_tools(), stream_of("answered")])

    events = await collect(run_turn(client, tools, [], USAGE, model=MODEL))

    assert tools.calls == [("search_entry_index", '{"query": "x"}')]
    assert [e.name for e in events if isinstance(e, ToolInvoked)] == ["search_entry_index"]
    assert events[-1].reply == "answered"


class OverlappingTools(FakeTools):
    """
    The first call waits until the second has started, so the round finishes
    only if the two run at once, and the first finishes last.
    """

    def __init__(self) -> None:
        super().__init__()
        self.second_started = asyncio.Event()

    def progress_code(self, name: str) -> str:
        return "code_lookup" if name.startswith("github_") else "knowledge_lookup"

    async def run(self, name: str, arguments: str) -> str:
        self.calls.append((name, arguments))
        if name == "search_entry_index":
            await asyncio.wait_for(self.second_started.wait(), timeout=1)
        else:
            self.second_started.set()
        return f"result of {name}"


async def wants_two_tools():
    first = MagicMock(index=0, id="call_1", type="function")
    first.function = MagicMock(arguments="{}")
    first.function.name = "search_entry_index"
    second = MagicMock(index=1, id="call_2", type="function")
    second.function = MagicMock(arguments="{}")
    second.function.name = "github_get_file_contents"
    yield MagicMock(choices=[MagicMock(delta=MagicMock(content=None, tool_calls=[first, second]), finish_reason=None)])
    yield MagicMock(choices=[MagicMock(delta=MagicMock(content=None, tool_calls=None), finish_reason="tool_calls")])


async def test_a_round_s_calls_run_at_once_and_answer_in_the_order_asked():
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[wants_two_tools(), stream_of("answered")])

    events = await collect(run_turn(client, OverlappingTools(), [], USAGE, model=MODEL))

    started = [(e.name, e.progress_code) for e in events if isinstance(e, ToolStarted)]
    # GitHub finished first; the round was then still waiting on the CV, which
    # the line already said — so it did not change.
    assert started == [("search_entry_index", "knowledge_lookup")]
    tool_messages = [m for m in events[-1].history if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_messages] == ["call_1", "call_2"]
    assert tool_messages[0]["content"] == "result of search_entry_index"


async def test_history_keeps_the_tool_call_pairing():
    """run_eval walks this structure to attribute failures to a retrieval step."""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[wants_tools(), stream_of("answered")])

    finished = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    assistant = next(m for m in finished.history if m.get("tool_calls"))
    tool = next(m for m in finished.history if m.get("role") == "tool")
    assert assistant["tool_calls"][0]["function"]["name"] == "search_entry_index"
    assert tool["tool_call_id"] == assistant["tool_calls"][0]["id"]


async def test_the_tool_budget_is_bounded_and_still_answers():
    """
    A model that never stops asking for tools must terminate, not spin on paid
    calls — and the hirer must still get something. The last call goes out with
    tools switched off.
    """
    client = MagicMock()
    create = AsyncMock(
        side_effect=[*(wants_tools() for _ in range(MAX_TOOL_ROUNDS)), stream_of("what I found")]
    )
    client.chat.completions.create = create

    finished = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    assert create.await_count == MAX_TOOL_ROUNDS + 1
    assert create.await_args.kwargs["tool_choice"] == "none"
    assert finished.reply == "what I found"


async def test_an_empty_reply_is_not_appended_to_history():
    """
    An empty assistant message used to be stored and echoed back, so the client
    sent a blank turn on its next question.
    """
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=lambda **kw: stream_of())

    finished = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    assert finished.history == []


async def test_a_second_turn_starts_clean():
    """
    The state fix, stated as a test. The old class accumulated its reply and
    tool counts on the instance, so a reused one reported the previous turn's.
    """
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=lambda **kw: stream_of("first"))
    first = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    client.chat.completions.create = AsyncMock(side_effect=lambda **kw: stream_of("second"))
    second = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    assert first.reply == "first"
    assert second.reply == "second", "a turn must not inherit the last one's reply"


async def test_a_round_reports_why_it_stopped():
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=lambda **kw: stream_of("hi"))

    events = await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL))

    assert [e.finish_reason for e in events if isinstance(e, RoundFinished)] == ["stop"]


async def test_text_written_alongside_a_tool_call_is_kept():
    """
    A model may say something before it asks for a tool. That text is part of
    the reply the hirer saw stream past, and it travels with the tool call in
    the history the next round sends.
    """
    def preamble_then_tools():
        async def chunks():
            yield MagicMock(
                choices=[MagicMock(delta=MagicMock(content="Let me check. ", tool_calls=None), finish_reason=None)]
            )
            async for chunk in wants_tools():
                yield chunk

        return chunks()

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[preamble_then_tools(), stream_of("Found it.")])

    finished = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    assert finished.reply == "Let me check. Found it."
    asked = next(m for m in finished.history if m.get("tool_calls"))
    assert asked["content"] == "Let me check. "
    assert finished.history[-1] == {"role": "assistant", "content": "Found it."}


async def test_every_call_goes_to_the_model_the_turn_was_given():
    client = MagicMock()
    create = AsyncMock(side_effect=[wants_tools(), stream_of("answered")])
    client.chat.completions.create = create

    await collect(run_turn(client, FakeTools(), [], USAGE, model=ChatModel("gpt-x", "high")))

    for call in create.await_args_list:
        assert call.kwargs["model"] == "gpt-x"
        assert call.kwargs["reasoning_effort"] == "high"


def test_a_model_without_an_effort_sends_none():
    """Left out, not sent empty: a model that does not reason rejects it."""
    assert ChatModel("gpt-4.1-mini").call_options() == {"model": "gpt-4.1-mini"}


class CVFirstTools(OverlappingTools):
    """The CV answers at once; GitHub takes a moment longer."""

    async def run(self, name: str, arguments: str) -> str:
        self.calls.append((name, arguments))
        if name.startswith("github_"):
            await asyncio.sleep(0.05)
        return f"result of {name}"


async def test_the_progress_line_moves_to_what_the_round_still_waits_on():
    """Left on the first call's line, the hirer would read 'Searching the CV…' while GitHub was the wait."""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=[wants_two_tools(), stream_of("answered")])

    events = await collect(run_turn(client, CVFirstTools(), [], USAGE, model=MODEL))

    started = [(e.name, e.progress_code) for e in events if isinstance(e, ToolStarted)]
    assert started == [("search_entry_index", "knowledge_lookup"), ("github_get_file_contents", "code_lookup")]
    invoked = [e.name for e in events if isinstance(e, ToolInvoked)]
    assert invoked == ["search_entry_index", "github_get_file_contents"]


class RaisingProvider:
    """A provider that breaks the never-raises promise."""

    revision = 0

    def list_tools(self):
        return []

    def describe(self, name):
        return None

    async def call_tool(self, name, arguments):
        raise RuntimeError("boom")


async def test_a_provider_that_raises_costs_one_call_not_the_turn():
    from app.services.chat.model_tools import ModelTools

    assert await ModelTools(RaisingProvider()).run("anything", "{}") == "Tool 'anything' failed to execute."


class BigResultTools(FakeTools):
    """Every call returns a large result, so a turn crosses its budget."""

    async def run(self, name: str, arguments: str) -> str:
        self.calls.append((name, arguments))
        return "x" * 1000


class RecordingModel:
    """Stands in for `chat.completions.create`: notes what each call was sent, then answers in turn."""

    def __init__(self, *responses) -> None:
        self.responses = list(responses)
        self.sent: list[list[dict]] = []

    async def __call__(self, **kwargs):
        self.sent.append([dict(message) for message in kwargs["messages"]])
        return self.responses.pop(0)


async def test_results_already_read_in_this_turn_are_fitted_to_the_budget():
    """One question reading big results round after round must not grow without bound."""
    model = RecordingModel(wants_tools(), wants_tools(), wants_tools(), stream_of("answered"))
    client = MagicMock()
    client.chat.completions.create = model
    budget = ResultsBudget(limit_chars=500, trim_to_chars=500)

    await collect(run_turn(client, BigResultTools(), [], USAGE, model=MODEL, tool_results_budget=budget))

    first, second, third = 1, 3, 5  # [call, result] per round
    # Call 3: round 1 has been read once — spared — and round 2 not at all.
    assert model.sent[2][first]["content"] == "x" * 1000
    # Call 4: round 1 has been read twice and is trimmed; round 2, read once,
    # and round 3, unread, go in whole.
    assert model.sent[3][first]["content"].startswith("[An earlier result of")
    assert model.sent[3][second]["content"] == "x" * 1000
    assert model.sent[3][third]["content"] == "x" * 1000


async def test_a_turn_with_no_tools_sends_no_tool_options():
    """
    The full-context mode can run with no tool server. OpenAI refuses an empty
    `tools` list, and `tool_choice` without tools, so neither is sent: the call
    is a plain completion.
    """
    client = MagicMock()
    create = AsyncMock(return_value=stream_of("from the CV in the prompt"))
    client.chat.completions.create = create

    finished = (await collect(run_turn(client, FakeTools(schemas=[]), [], USAGE, model=MODEL)))[-1]

    assert "tools" not in create.await_args.kwargs
    assert "tool_choice" not in create.await_args.kwargs
    assert finished.reply == "from the CV in the prompt"


async def test_a_turn_with_tools_offers_them():
    client = MagicMock()
    create = AsyncMock(return_value=stream_of("answered"))
    client.chat.completions.create = create

    await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL))

    assert create.await_args.kwargs["tools"] == [SEARCH_SCHEMA]


async def test_the_usage_chunk_is_logged_and_not_read_as_a_reply(caplog):
    """With usage asked for, the stream ends on a chunk with no choices. It
    must not be indexed as a reply, and its counts go to the log."""
    async def chunks():
        async for chunk in stream_of("hello"):
            yield chunk
        usage = MagicMock(prompt_tokens=1200, completion_tokens=30)
        usage.prompt_tokens_details = MagicMock(cached_tokens=1024)
        yield MagicMock(choices=[], usage=usage)

    client = MagicMock()
    create = AsyncMock(return_value=chunks())
    client.chat.completions.create = create

    with caplog.at_level("INFO"):
        finished = (await collect(run_turn(client, FakeTools(), [], USAGE, model=MODEL)))[-1]

    assert finished.reply == "hello"
    assert create.await_args.kwargs["stream_options"] == {"include_usage": True}
    [record] = [r for r in caplog.records if r.getMessage() == "Model call usage"]
    assert (record.prompt_tokens, record.cached_tokens, record.completion_tokens) == (1200, 1024, 30)
