"""
A chat turn, composed.

Three stages, each ignorant of the others: `run_turn` talks to the model,
`recorded` writes the transcript, and the route encodes whatever comes out. This
module only wires them together and decides what a failure looks like from the
outside.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace

from openai import AsyncOpenAI

from app.common.config import Settings
from app.common.context import conversation_id_var, current_request_id, token_sub_var
from app.common.logging.logging import logger
from app.common.models import ChatRequest, TokenContext, Usage
from app.repositories.base import TranscriptRepository
from app.services.chat.events import (
    ModelCalled,
    RoundFinished,
    TokenProduced,
    ToolInvoked,
    ToolStarted,
    TurnEvent,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)
from app.services.chat import history as signed_history
from app.services.chat.prompt import build_messages
from app.services.chat.recording import record_question, recorded
from app.services.chat.model_tools import ModelTools
from app.services.chat.budget import ResultsBudget
from app.services.chat.turn import ChatModel, run_turn
from app.services.tools import ToolResultsBudget

__all__ = [
    "ChatModel",
    "ModelTools",
    "ModelCalled",
    "RoundFinished",
    "TokenProduced",
    "ToolInvoked",
    "ToolStarted",
    "TurnEvent",
    "TurnFailed",
    "TurnFinished",
    "TurnStarted",
    "answer",
]

# What a hirer is told when a turn breaks. Deliberately fixed: the detail is in the logs.
FAILURE_MESSAGE = "Something went wrong generating that reply. Please try again."


async def answer(
    request: ChatRequest,
    token: TokenContext,
    client: AsyncOpenAI,
    tools: ModelTools,
    settings: Settings,
    cv_section: str = "",
    tool_results_budget: ToolResultsBudget = ToolResultsBudget(),
    transcripts: TranscriptRepository | None = None,
    endpoint: str = "/chat/stream",
    question_key: uuid.UUID | None = None,
    earlier_conversation: uuid.UUID | None = None,
) -> AsyncIterator[TurnEvent]:
    """
    Everything one question needs, start to finish.

    The question is stored before the model is called, which is what guarantees
    it survives whatever happens next. A retry finds it already there, in
    `earlier_conversation`, and stores it only if the earlier attempt could not.

    `settings` is read here and handed down as the values each stage needs, so
    nothing below this function reaches for configuration of its own.

    `cv_section` is what the knowledge mode adds to the system prompt — the
    whole CV under full context, nothing under retrieval. A string, so the turn
    never learns which mode is running.
    """
    yield TurnStarted()

    token_sub_var.set(token.sub)
    request_id = current_request_id()
    key = settings.history_signing_secret
    model = ChatModel(settings.openai_model, settings.openai_reasoning_effort)

    # Believed only if the server signed it, for this grant and conversation.
    # Otherwise it is dropped, and with it the conversation it claimed to
    # continue: a fresh start, as for a conversation id that is not the
    # caller's.
    history, continuing = request.history, request.conversation_id
    if not signed_history.verify(key, token.jti, continuing, history, request.history_signature):
        logger.warning(
            "History refused: not signed by this server for this conversation",
            extra={"request_id": request_id, "entries": len(history)},
        )
        history, continuing = [], None

    if earlier_conversation is not None:
        conversation_id: uuid.UUID | None = earlier_conversation
        conversation_id_var.set(str(earlier_conversation))
    else:
        conversation_id = await record_question(
            transcripts,
            token=token,
            message=request.message,
            conversation_id=continuing,
            endpoint=endpoint,
            request_id=request_id,
            question_key=question_key,
        )

    events = recorded(
        run_turn(
            client=client,
            tools=tools,
            messages=build_messages(request.message, history, settings.system_prompt, cv_section),
            usage=Usage(
                used=token.used_queries,
                remaining=token.remaining_queries,
                max=token.max_queries,
            ),
            model=model,
            tool_results_budget=ResultsBudget.of(
                tool_results_budget.for_grant(token.kind), tool_results_budget.trim_to_fraction
            ),
        ),
        transcripts=transcripts,
        token=token,
        conversation_id=conversation_id,
        endpoint=endpoint,
        request_id=request_id,
        model=model.name,
        log_content=settings.log_chat_content,
    )

    try:
        async for event in events:
            if isinstance(event, TurnFinished):
                # Signed last, once the recorder has said which conversation
                # this history belongs to.
                event = replace(
                    event,
                    history_signature=signed_history.sign(
                        key, token.jti, event.conversation_id, event.history
                    ),
                )
            yield event
    except GeneratorExit:
        # The client hung up. There is nobody left to read a failure frame, and
        # re-raising is what lets the recorder finalise and store the partial.
        raise
    except Exception:
        # This happened after the 200 was already on the wire, so the only way
        # to say so is in the stream itself. Without it the client sees a reply
        # that simply stops — indistinguishable from a dropped connection.
        # CancelledError is a BaseException and passes through untouched.
        logger.exception("Chat turn failed", extra={"request_id": request_id})
        yield TurnFailed(message=FAILURE_MESSAGE)
