"""
Building the application.

Separate from `main.py` so that importing the factory does not build an app —
and therefore does not read the environment. `main.py` is the ASGI entrypoint
and does build one; a test imports this module instead and builds its own.
"""
import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.common.config import Settings, get_settings
from app.common.exceptions import AppError
from app.common.logging.logging import logger
from app.common.middleware import RequestContextMiddleware
from app.openai.client import get_openai_client
from app.routes.admin import router as admin_router
from app.routes.auth import router as auth_router
from app.routes.chat import router as chat_router
from app.routes.health import router as health_router
from app.routes.media import router as media_router
from app.routes.session import router as session_router
from app.services.chat import ModelTools
from app.services.knowledge import build_knowledge
from app.services.media import load_media
from app.services.tools import ToolRouter, load_tool_servers, open_tool_router, unknown_tool_mentions


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    logger.info(
        f'Starting chat server, in {"DEV" if settings.dev_mode else "PROD"} mode.',
        extra={"app": app},
    )
    # Before the socket is bound, so a server with no CV never gets the chance
    # to answer from nothing. Raising here makes uvicorn exit rather than serve,
    # which is what turns a broken resources mount into a failed deploy instead
    # of a live site that denies everything it is asked.
    knowledge = build_knowledge(settings.cv_knowledge, settings.resources_dir)
    await knowledge.load()
    logger.info("Knowing the CV by mode", extra={"mode": knowledge.mode, "model": settings.openai_model})
    app.state.cv_knowledge = knowledge
    app.state.media = await asyncio.to_thread(load_media, settings.resources_dir)
    # After the corpus, which the CV's tools, when the mode has any, are built
    # from. An optional server that does not answer is left out; a required
    # one failing stops startup.
    optional = await load_tool_servers(settings.tool_servers_path, os.environ)
    tool_router = await open_tool_router(knowledge.tool_servers(), optional)
    app.state.model_tools = ModelTools(tool_router)
    app.state.tool_results_budget = optional.budget
    warn_on_unknown_tools(settings.system_prompt, tool_router)
    try:
        yield
    finally:
        logger.info("Stopping chat server.", extra={"app": app})
        await tool_router.close()
    logger.debug("Closing chat client.", extra={"client": get_openai_client()})
    await get_openai_client().close()


def warn_on_unknown_tools(system_prompt: str, tools: ToolRouter) -> None:
    """
    Log tool-like names in the system prompt that no server offers.

    The prompt is not in the repository, so a renamed tool goes on being named
    there until someone notices; this is the noticing. See `tools/mentions.py`.
    """
    offered = [tool.name for tool in tools.list_tools()]
    unknown = unknown_tool_mentions(system_prompt, offered, tools.pending_prefixes())
    if unknown:
        logger.warning(
            "The system prompt names tools no server offers",
            extra={"names": unknown, "offered": offered},
        )


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    The one place a domain exception becomes a status code.

    Renders the same `{"detail": ...}` body FastAPI produces for an
    HTTPException, so nothing downstream — a client, a test, the frontend's
    error handling — can tell which of the two a given 401 came from.
    """
    assert isinstance(exc, AppError)
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


def create_app(settings: Settings | None = None) -> FastAPI:
    """
    Build the application.

    A factory rather than a module-level `FastAPI(...)`, because constructing it
    reads configuration — the docs URLs and the CORS list both key off DEV_MODE —
    and doing that at import is what made importing this module require a fully
    configured environment. A test can now build an app against its own settings
    instead of arranging the environment before its own import statements.
    """
    settings = settings or get_settings()

    app = FastAPI(
        lifespan=lifespan,
        docs_url="/docs" if settings.dev_mode else None,
        redoc_url="/redoc" if settings.dev_mode else None,
        openapi_url="/openapi.json" if settings.dev_mode else None,
    )

    app.add_middleware(
        CORSMiddleware,
        # Concrete origins, never "*": the refresh cookie makes these credentialed
        # requests, and a browser refuses one whose Access-Control-Allow-Origin is a
        # wildcard. In production the frontend and the API share an origin behind
        # Caddy anyway, so this only really governs dev on :3000.
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    # Added last, for future observability, so it wraps outermost and every log line
    # of the request — CORS included — carries the correlation id.
    app.add_middleware(RequestContextMiddleware)

    app.add_exception_handler(AppError, app_error_handler)

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(session_router)
    app.include_router(chat_router)
    app.include_router(media_router)
    app.include_router(admin_router)
    return app
