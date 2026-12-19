"""
What happens before the socket is bound.

No HTTP-level test reaches this: `conftest` drives the app through
`httpx.ASGITransport`, which has no lifespan support at all, so the index those
tests use is built lazily on first search. The startup contract therefore needs
testing here or nowhere.
"""
from unittest.mock import AsyncMock

import pytest

from app.factory import create_app, lifespan
from app.services.search import CVSearch, get_search


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """Point the lifespan's composition at a fixture corpus.

    `get_search` is the composition root for search, and the lifespan calls it
    rather than taking it as an argument — a lifespan has no `Depends` and so
    no `dependency_overrides`. Swapping the provider is the seam that leaves.

    The client is patched for the same reason: shutdown closes a process-wide
    AsyncOpenAI, which left real would hand the next test a closed one.

    GitHub's token is removed because `backend/.env` may hold a real one, and
    the lifespan would then connect to GitHub from a test.
    """
    def _corpus(**records: str) -> CVSearch:
        for name, text in records.items():
            (tmp_path / f"{name}.md").write_text(text)
        search = CVSearch(resources_dir=tmp_path)
        monkeypatch.setattr("app.factory.get_search", lambda: search)
        return search

    get_search.cache_clear()
    monkeypatch.delenv("GITHUB_MCP_TOKEN", raising=False)
    monkeypatch.setattr("app.factory.get_openai_client", lambda: AsyncMock())
    yield _corpus
    get_search.cache_clear()


@pytest.fixture
def app():
    """An application of this test's own, which is what the factory is for."""
    return create_app()


async def test_startup_refuses_an_empty_corpus(corpus, app):
    """The point of building at startup: a server with no CV never reaches the
    port. The container then fails its healthcheck and the deploy goes red,
    rather than the site going live answering nothing."""
    corpus()

    with pytest.raises(RuntimeError, match="No CV records"):
        async with lifespan(app):
            pass


async def test_startup_builds_the_index(corpus, app):
    """The ordinary case: the corpus is in memory before the first request, so
    nothing has to read it during one."""
    search = corpus(iedi="---\ntitle: iEDI\ntype: experience\ntags: [python]\n---\nA monolith.\n")

    async with lifespan(app):
        hits = await search.search(query="monolith")

    assert [h.file for h in hits] == ["iedi.md"]

async def test_startup_connects_the_cv_s_tools(corpus, app):
    """The route reads the tools from the application, so the lifespan must
    have put them there — and with no token set, only the CV's."""
    corpus(iedi="---\ntitle: iEDI\ntype: experience\ntags: [python]\n---\nA monolith.\n")

    async with lifespan(app):
        names = [schema["function"]["name"] for schema in app.state.model_tools.schemas()]

    assert names == ["search_entry_index", "read_entry_full"]
