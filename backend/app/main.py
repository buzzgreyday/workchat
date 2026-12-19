"""
Public-facing chat backend for the CV agent.

Hirers hit /chat/stream with a message; this calls the model with the tools
its MCP servers offer — the CV's own (search_entry_index, read_entry_full) and
any remote ones configured — runs the ones it asks for, and streams the
model's answer back.

The module is only the ASGI entrypoint — `uvicorn app.main:app`, which the
Dockerfile and both compose files name. Everything it is made of lives in
`app/factory.py`, so that importing the factory does not read the environment
and a test can build an application without one.
"""
from app.factory import create_app

app = create_app()
