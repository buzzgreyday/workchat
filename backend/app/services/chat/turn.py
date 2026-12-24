"""
One turn: call the model, run whatever tools it asks for, repeat until it
answers.

The loop exists once. It used to exist twice — once yielding SSE bytes and once
building a JSON body — because the transport was baked into it. Here it yields
domain events and a caller decides what to do with them, which is the whole
reason the duplication is gone.

Everything a turn accumulates lives in locals. There is no instance, so a second
call cannot inherit the first one's tool counts, reply or messages.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionMessageParam,
    ChatCompletionToolMessageParam,
)
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall

from app.common.config import MAX_TOOL_ROUNDS
from app.common.logging.logging import logger
from app.common.models import Usage
from app.services.chat.events import (
    ModelCalled,
    RoundFinished,
    TokenProduced,
    ToolInvoked,
    ToolStarted,
    TurnEvent,
    TurnFinished,
)
from app.services.chat.budget import ResultsBudget, fit_tool_results
from app.services.chat.prompt import strip_system
from app.services.chat.model_tools import ModelTools, ToolCall, ToolCallFunction


@dataclass(frozen=True, slots=True)
class ChatModel:
    """Which model a turn calls, and how hard it is asked to think. Every call
    in a turn uses the same one."""

    name: str
    reasoning_effort: str | None = None

    def call_options(self) -> dict[str, Any]:
        """
        What every chat call sends about the model.

        `reasoning_effort` only when one is set: a model that does not reason
        rejects the parameter, so it is left out rather than sent empty.
        """
        options: dict[str, Any] = {"model": self.name}
        if self.reasoning_effort:
            options["reasoning_effort"] = self.reasoning_effort
        return options


async def run_turn(
    client: AsyncOpenAI,
    tools: ModelTools,
    messages: list[ChatCompletionMessageParam],
    usage: Usage,
    *,
    model: ChatModel,
    max_rounds: int = MAX_TOOL_ROUNDS,
    tool_results_budget: ResultsBudget | None = None,
) -> AsyncIterator[TurnEvent]:
    """
    Yields the reply as it is written, then one TurnFinished.

    `messages` is mutated as the turn proceeds — tool calls and their results
    have to be in the list the next round sends — and handed back on the
    terminal event with the system prompt stripped.

    Before every model call, the tool results the model has already read — in
    earlier turns, and in this turn's earlier rounds — are fitted to
    `tool_results_budget` (services/chat/budget.py). Two rounds are spared: the
    one just run, which the model has not read yet and the call is for, and the
    one before it, read only once. Without the second, a result fetched, read
    and trimmed by the next round could be fetched again, trimmed again, and
    the turn would spend its rounds re-reading. None leaves every result as it is.
    """
    reply = ""
    # Where each round's messages began, the history counting as the first.
    # Fitting stops at the second-to-last, sparing the last two rounds.
    round_starts = [len(messages)]

    for _ in range(max_rounds):
        _fit_read_results(messages, _spared_from(round_starts), tool_results_budget)
        round_ = _Round()
        async for event in round_.run(client, tools, model, messages):
            yield event
        reply += round_.content

        if round_.finish_reason != "tool_calls":
            _append_assistant(messages, round_.content)
            break

        calls = _assemble(round_.pending)
        round_starts.append(len(messages))
        messages.append(_assistant_tool_call_message(round_.content, calls))
        async for event in _run_tools(tools, calls, messages):
            yield event
    else:
        # The budget ran out with the model still asking for tools. Ending
        # here would end on whatever had streamed — usually nothing, since a
        # model still calling tools has not written prose yet. One more round
        # with tools switched off turns the cap into a thinner answer built
        # from what was already fetched.
        logger.warning("Tool-call rounds exhausted without a final reply", extra={"max_rounds": max_rounds})
        _fit_read_results(messages, _spared_from(round_starts), tool_results_budget)
        round_ = _Round()
        async for event in round_.run(client, tools, model, messages, tool_choice="none"):
            yield event
        reply += round_.content
        _append_assistant(messages, round_.content)

    yield TurnFinished(
        reply=reply,
        history=cast(list[dict[str, Any]], strip_system(messages)),
        usage=usage,
        finish_reason=round_.finish_reason,
    )


@dataclass(slots=True)
class _Round:
    """
    One model call, and what it said.

    Its events go out as they happen; what the turn needs afterwards — the
    text, why the model stopped, the tool calls it assembled — stays here to
    be read once the stream is done, which an async generator cannot return.
    """

    content: str = ""
    finish_reason: str | None = None
    pending: dict[int, dict[str, Any]] = field(default_factory=dict)

    async def run(
        self,
        client: AsyncOpenAI,
        tools: ModelTools,
        model: ChatModel,
        messages: list[ChatCompletionMessageParam],
        **options: Any,
    ) -> AsyncIterator[TurnEvent]:
        yield ModelCalled()
        response = await client.chat.completions.create(
            **model.call_options(),
            messages=messages,
            **_tool_options(tools.schemas(), options),
            stream=True,
            # Asked for so every call's cost is in the log: the knowledge modes
            # trade a long cached prompt against tool rounds, and that trade
            # cannot be judged without counting both.
            stream_options={"include_usage": True},
        )
        async for chunk in response:
            if not chunk.choices:
                # The usage chunk, last in the stream, carries no choices.
                _log_usage(model, chunk.usage)
                continue
            choice = chunk.choices[0]
            if choice.finish_reason:
                self.finish_reason = choice.finish_reason
            if choice.delta.content:
                self.content += choice.delta.content
                yield TokenProduced(text=choice.delta.content)
            _accumulate_tool_calls(choice.delta.tool_calls, self.pending)
        yield RoundFinished(finish_reason=self.finish_reason)


def _log_usage(model: ChatModel, usage: Any) -> None:
    """
    One model call's tokens, as a log line: prompt, the part of it the
    provider's cache served, and the reply.

    A log line rather than a column: it is for measuring, by request id, and
    a figure in the database would be one more thing the retention policy has
    to cover for no reader.
    """
    if usage is None:
        return
    details = getattr(usage, "prompt_tokens_details", None)
    logger.info(
        "Model call usage",
        extra={
            "model": model.name,
            "prompt_tokens": usage.prompt_tokens,
            "cached_tokens": getattr(details, "cached_tokens", None) or 0,
            "completion_tokens": usage.completion_tokens,
        },
    )


def _tool_options(schemas: list[Any], options: dict[str, Any]) -> dict[str, Any]:
    """
    The tools and tool options a call sends — none at all when there are no tools.

    The full-context mode can run with no tool server, and OpenAI refuses an
    empty `tools` list outright, as it does `tool_choice` without tools. Left
    out, the call is a plain completion, which is what a turn without tools is.
    """
    if not schemas:
        return {key: value for key, value in options.items() if key != "tool_choice"}
    return {"tools": schemas, **options}


def _accumulate_tool_calls(
    deltas: list[ChoiceDeltaToolCall] | None, pending: dict[int, dict[str, Any]]
) -> None:
    """
    Reassemble tool calls arriving a fragment at a time.

    A provider sends the id on one chunk, the name on another and the arguments
    across several, keyed by index — so this is a small parser, kept out of the
    loop above so that loop reads as orchestration.
    """
    for delta in deltas or []:
        # A custom (non-function) tool call has nothing this service can run.
        # The non-streaming path filtered these and warned; the streaming path
        # never looked, and would assemble a nonsense call from one.
        if getattr(delta, "type", "function") not in ("function", None):
            logger.warning("Ignoring a tool call this service cannot run", extra={"type": delta.type})
            continue
        entry = pending.setdefault(delta.index, {"id": None, "name": None, "arguments": ""})
        if delta.id:
            entry["id"] = delta.id
        if delta.function and delta.function.name:
            entry["name"] = delta.function.name
        if delta.function and delta.function.arguments:
            entry["arguments"] += delta.function.arguments


def _assemble(pending: dict[int, dict[str, Any]]) -> list[ToolCall]:
    return [
        ToolCall(id=entry["id"], function=ToolCallFunction(name=entry["name"] or "", arguments=entry["arguments"]))
        for entry in pending.values()
    ]


async def _run_tools(
    tools: ModelTools, calls: list[ToolCall], messages: list[ChatCompletionMessageParam]
) -> AsyncIterator[TurnEvent]:
    """
    Run a round's calls at once, and append their results in the order asked.

    Concurrently, because a model that asks for three entries in one round is
    asking for three independent reads, and a remote one can take a second
    each. The results still go into `messages` in the model's order, which is
    the order its `tool_calls` listed them in.

    The progress line says what the round is still waiting on. Announcing every
    call before any ran left the line on whichever came last — "Reading the
    code on GitHub…" while the CV search was the slow one — so the first call
    is announced, and each time a call finishes the line moves to the first
    one still running, if that is a different kind of lookup.
    """
    for call in calls:
        if not call.is_runnable:
            # Incomplete across the chunks that carried it. Sending a tool
            # message with a null id is rejected by the next request, so the
            # turn is better off without it.
            logger.warning("Dropping an incomplete tool call", extra={"name": call.function.name})
    runnable = [call for call in calls if call.is_runnable]
    if not runnable:
        return

    for call in runnable:
        logger.info("Running a tool for the model", extra={"tool": call.function.name})
    tasks = [asyncio.ensure_future(tools.run(call.function.name, call.function.arguments)) for call in runnable]
    showing = tools.progress_code(runnable[0].function.name)
    yield ToolStarted(name=runnable[0].function.name, progress_code=showing)

    try:
        pending: set[asyncio.Future[str]] = set(tasks)
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for call, task in zip(runnable, tasks):
                if task in done:
                    yield ToolInvoked(name=call.function.name)
            waiting_on = _first_still_running(runnable, tasks)
            if waiting_on is not None and tools.progress_code(waiting_on.function.name) != showing:
                showing = tools.progress_code(waiting_on.function.name)
                yield ToolStarted(name=waiting_on.function.name, progress_code=showing)
    finally:
        # A client hanging up closes this generator mid-round; the calls it
        # left running are not anybody's any more.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    for call, task in zip(runnable, tasks):
        tool_message: ChatCompletionToolMessageParam = {
            "role": "tool",
            "tool_call_id": cast(str, call.id),
            "content": task.result(),
        }
        messages.append(tool_message)


def _spared_from(round_starts: Sequence[int]) -> int:
    """Where the last two rounds begin: everything before is open to fitting."""
    return round_starts[max(0, len(round_starts) - 2)]


def _fit_read_results(messages: list[ChatCompletionMessageParam], until: int, budget: ResultsBudget | None) -> None:
    """Fit the tool results before `until` to `budget`, in place."""
    if budget is None:
        return
    read = cast(list[dict[str, Any]], messages[:until])
    messages[:until] = cast(list[ChatCompletionMessageParam], fit_tool_results(read, budget))


def _first_still_running(calls: Sequence[ToolCall], tasks: Sequence[asyncio.Future[str]]) -> ToolCall | None:
    return next((call for call, task in zip(calls, tasks) if not task.done()), None)


def _append_assistant(messages: list[ChatCompletionMessageParam], content: str) -> None:
    """
    Record what the model said, if it said anything.

    An empty assistant message used to be appended unconditionally, returned in
    the history and sent back by the client on its next turn — a blank entry in
    the transcript that the model then had to read past.
    """
    if not content:
        return
    message: ChatCompletionAssistantMessageParam = {"role": "assistant", "content": content}
    messages.append(message)


def _assistant_tool_call_message(content: str, calls: list[ToolCall]) -> ChatCompletionMessageParam:
    """The assistant turn that asked for tools, in the shape the next round needs."""
    return cast(
        ChatCompletionMessageParam,
        {
            "role": "assistant",
            "content": content or None,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.function.name, "arguments": call.function.arguments},
                }
                for call in calls
                if call.is_runnable
            ],
        },
    )
