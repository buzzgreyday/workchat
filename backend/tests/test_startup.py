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
from app.services.knowledge import CVKnowledge, build_knowledge


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """Point the lifespan's composition at a fixture corpus, in a chosen mode.

    `build_knowledge` is the composition root for the CV, and the lifespan
    calls it rather than taking it as an argument — a lifespan has no
    `Depends` and so no `dependency_overrides`. Swapping it is the seam that
    leaves.

    The client is patched for the same reason: shutdown closes a process-wide
    AsyncOpenAI, which left real would hand the next test a closed one.

    GitHub's token is removed because `backend/.env` may hold a real one, and
    the lifespan would then connect to GitHub from a test.
    """
    def _corpus(mode: str = "rag", **records: str) -> CVKnowledge:
        for name, text in records.items():
            (tmp_path / f"{name}.md").write_text(text)
        knowledge = build_knowledge(mode, tmp_path)
        monkeypatch.setattr("app.factory.build_knowledge", lambda _mode, _dir: knowledge)
        return knowledge

    monkeypatch.delenv("GITHUB_MCP_TOKEN", raising=False)
    monkeypatch.setattr("app.factory.get_openai_client", lambda: AsyncMock())
    return _corpus


@pytest.fixture
def app():
    """An application of this test's own, which is what the factory is for."""
    return create_app()


@pytest.mark.parametrize("mode", ["rag", "cag"])
async def test_startup_refuses_an_empty_corpus(corpus, app, mode):
    """The point of building at startup: a server with no CV never reaches the
    port. The container then fails its healthcheck and the deploy goes red,
    rather than the site going live answering nothing. In either mode."""
    corpus(mode)

    with pytest.raises(RuntimeError, match="No CV records"):
        async with lifespan(app):
            pass


async def test_startup_builds_the_index(corpus, app):
    """The ordinary case: the corpus is in memory before the first request, so
    nothing has to read it during one."""
    knowledge = corpus(iedi="---\ntitle: iEDI\ntype: experience\ntags: [python]\n---\nA monolith.\n")

    async with lifespan(app):
        hits = await knowledge.search.search(query="monolith")  # type: ignore[attr-defined]

    assert [h.file for h in hits] == ["iedi.md"]

async def test_startup_connects_the_cv_s_tools(corpus, app):
    """The route reads the tools from the application, so the lifespan must
    have put them there — and with no token set, only the CV's."""
    corpus(iedi="---\ntitle: iEDI\ntype: experience\ntags: [python]\n---\nA monolith.\n")

    async with lifespan(app):
        names = [schema["function"]["name"] for schema in app.state.model_tools.schemas()]

    assert names == ["search_entry_index", "read_entry_full"]


async def test_full_context_offers_no_cv_tools_and_carries_the_cv(corpus, app):
    """Under CV_KNOWLEDGE=cag the model is given the records rather than a way
    to find them: no CV tools, and every record in the prompt section."""
    corpus("cag", iedi="---\ntitle: iEDI\ntype: experience\ntags: [python]\n---\nA Monolith.\n")

    async with lifespan(app):
        names = [schema["function"]["name"] for schema in app.state.model_tools.schemas()]
        section = app.state.cv_knowledge.system_prompt_section()

    assert names == []
    assert '<cv_record file="iedi.md">' in section
    assert "A Monolith." in section
