import hashlib
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials
from openai import AsyncOpenAI
from starlette.responses import StreamingResponse

from app.common.config import Settings, get_settings
from app.common.logging.logging import logger
from app.common.models import ChatRequest
from app.common import sse
from app.openai.client import get_openai_client
from app.repositories import (
    get_refresh_session_repository,
    get_token_repository,
    get_transcript_repository,
)
from app.repositories.base import RefreshSessionRepository, TokenRepository, TranscriptRepository
from app.services import chat as chat_service
from app.services.auth import Authenticator, bearer_scheme, get_authenticator
from app.services.knowledge import CVKnowledge
from app.services.media import MediaLibrary, media_section
from app.services.tools import ToolResultsBudget
from app.services.chat import (
    ModelCalled,
    ModelTools,
    TokenProduced,
    ToolStarted,
    TurnEvent,
    TurnFailed,
    TurnFinished,
    TurnStarted,
)

router = APIRouter(tags=["Chat"])


def get_tool_results_budget(request: Request) -> ToolResultsBudget:
    """The budget from tool-servers.json, which the lifespan read with the servers."""
    budget: ToolResultsBudget = request.app.state.tool_results_budget
    return budget


def get_model_tools(request: Request) -> ModelTools:
    """
    The tools the lifespan connected, shared by every request.

    Read from the application rather than built here: connecting a tool server
    is a handshake, sometimes over the network, and belongs to startup.
    """
    tools: ModelTools = request.app.state.model_tools
    return tools


def get_cv_section(request: Request) -> str:
    """
    What the lifespan loaded that the system prompt carries about the CV.

    Only the string goes on: the turn is told what to say, not what said it.
    The knowledge mode's part is empty under retrieval and the whole CV under
    full context; the media's is empty when there is none to show.
    """
    knowledge: CVKnowledge = request.app.state.cv_knowledge
    media: MediaLibrary = request.app.state.media
    sections = (knowledge.system_prompt_section(), media_section(media.listed))
    return "\n\n".join(filter(None, sections))


def wire(event: TurnEvent) -> dict[str, Any] | None:
    """
    A domain event as the browser reads it, or None for one it has no use for.

    The mapping lives at the HTTP boundary because that is what it is about.
    `ToolInvoked` and `RoundFinished` are how the recorder learns what a turn
    did; a client has no use for either, so they stop here.

    Progress goes out as a code and never a sentence: the words are the
    frontend's (`lib/copy.ts`). The code says what kind of work is happening and
    no more, so a tool's name and arguments, which the model chose, stop here too.
    """
    if isinstance(event, TurnStarted):
        return {"type": "state", "code": "preprocessing"}
    if isinstance(event, ModelCalled):
        return {"type": "state", "code": "composing"}
    if isinstance(event, ToolStarted):
        return {"type": "thought", "code": event.progress_code}
    if isinstance(event, TokenProduced):
        return {"type": "token", "value": event.text}
    if isinstance(event, TurnFinished):
        return {
            "type": "done",
            "reply": event.reply,
            "history": event.history,
            "history_signature": event.history_signature,
            "usage": event.usage.model_dump(),
            "conversation_id": str(event.conversation_id) if event.conversation_id else None,
        }
    if isinstance(event, TurnFailed):
        return {"type": "error", "message": event.message}
    return None


async def frames(events: AsyncIterator[TurnEvent]) -> AsyncIterator[bytes]:
    async for event in events:
        payload = wire(event)
        if payload is not None:
            yield sse.frame(payload)


@router.post(
    "/chat/stream",
    response_class=StreamingResponse,
    response_model=None,
    summary="Send a message to the AI",
    description="Send a message to the AI with chat history (requires authentication)",
    responses={
        200: {
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
            "description": "Server-Sent Events stream of the AI's reply.",
        }
    },
)
async def chat_stream(
    req: ChatRequest,
    question_key: Annotated[uuid.UUID, Header(alias="X-Idempotency-Key")],
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    tokens: TokenRepository = Depends(get_token_repository),
    sessions: RefreshSessionRepository = Depends(get_refresh_session_repository),
    authenticator: Authenticator = Depends(get_authenticator),
    client: AsyncOpenAI = Depends(get_openai_client),
    tools: ModelTools = Depends(get_model_tools),
    cv_section: str = Depends(get_cv_section),
    tool_results_budget: ToolResultsBudget = Depends(get_tool_results_budget),
    transcripts: TranscriptRepository = Depends(get_transcript_repository),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """
    The only chat endpoint.

    Client and tools arrive as dependencies so they can be swapped in tests
    while staying singletons in production.

    The question is spent here, in the body, rather than by a dependency.
    FastAPI resolves every dependency before it reports a body that failed
    validation, so a spending dependency charged a question for a request that
    was then refused — one over the length limit, say. The body only runs once
    the request is valid, so only a question that is asked is paid for.

    The client names each question with a key and repeats it to retry, which
    costs nothing further. The hash is made here, from the body: taken from the
    client, it would vouch for whatever the client chose to send with it.
    """
    message_hash = hashlib.sha256(req.message.encode()).hexdigest()
    paid = await authenticator.verify_and_consume(
        credentials, tokens, sessions, question_key, message_hash
    )
    token = paid.token
    logger.info(
        "Chat message received from user",
        extra={
            "token_details": {
                "sub": token.sub,
                "used_queries": token.used_queries,
                "max_queries": token.max_queries,
                "remaining_queries": token.remaining_queries,
            }
        },
    )
    if settings.log_chat_content:
        logger.debug(
            "Chat message content",
            extra={"user_message": req.message, "history": req.history},
        )

    events = chat_service.answer(
        request=req,
        token=token,
        client=client,
        tools=tools,
        settings=settings,
        cv_section=cv_section,
        tool_results_budget=tool_results_budget,
        transcripts=transcripts,
        endpoint="/chat/stream",
        question_key=question_key,
        earlier_conversation=paid.earlier_conversation,
    )
    return StreamingResponse(frames(events), media_type="text/event-stream")
