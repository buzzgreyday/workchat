"""
The two ways the chat knows the CV, and the one place that picks between them.

What retrieval's search finds is `test_search.py`'s business and what its tools
say is `test_cv_entries.py`'s; this is about what each mode hands the rest of
the application — tools, a prompt section — and that the full-context section
is the CV as written, in a fixed order.
"""
from datetime import datetime, timezone

import pytest

from app.common.config import CV_KNOWLEDGE_MODES
from app.services.chat.prompt import system_content
from app.services.indexing import scan
from app.services.knowledge import KNOWLEDGE_BY_MODE, build_knowledge
from app.services.knowledge.cag import CagKnowledge
from app.services.knowledge.rag import RagKnowledge


def _record(title: str, body: str) -> str:
    return f"---\ntitle: {title}\ntype: experience\ntags: [python]\n---\n{body}\n"


@pytest.fixture
def corpus(tmp_path):
    # Written out of alphabetical order, so a section in file-name order
    # cannot be the filesystem's order by accident.
    (tmp_path / "zeta.md").write_text(_record("Zeta", "Ran Kubernetes at Zeta."))
    (tmp_path / "alpha.md").write_text(_record("Alpha", "Built FastAPI services."))
    (tmp_path / "system-prompt.md").write_text("You are the prompt, not a record.")
    return tmp_path


def test_every_mode_the_setting_accepts_has_a_package():
    """config.py lists the modes it accepts without importing services; this
    keeps that list and the map that builds them in step."""
    assert set(KNOWLEDGE_BY_MODE) == set(CV_KNOWLEDGE_MODES)


@pytest.mark.parametrize("mode, kind", [("rag", RagKnowledge), ("cag", CagKnowledge)])
def test_build_knowledge_picks_the_mode(mode, kind, corpus):
    knowledge = build_knowledge(mode, corpus)
    assert isinstance(knowledge, kind)
    assert knowledge.mode == mode


# --- retrieval ----------------------------------------------------------------


async def test_retrieval_offers_one_required_server_and_no_prompt_section(corpus):
    knowledge = RagKnowledge(corpus)
    await knowledge.load()

    servers = knowledge.tool_servers()

    assert len(servers) == 1
    assert servers[0].required
    assert knowledge.system_prompt_section() == ""


async def test_retrieval_still_matches_without_regard_to_case(corpus):
    """The scan keeps the text as written now; lowercasing moved to the search."""
    knowledge = RagKnowledge(corpus)
    await knowledge.load()

    hits = await knowledge.search.search(query="KUBERNETES")

    assert [hit.file for hit in hits] == ["zeta.md"]


# --- full context -------------------------------------------------------------


async def test_full_context_offers_no_tools(corpus):
    knowledge = CagKnowledge(corpus)
    await knowledge.load()
    assert knowledge.tool_servers() == ()


async def test_full_context_carries_every_record_as_written_in_file_name_order(corpus):
    knowledge = CagKnowledge(corpus)
    await knowledge.load()

    section = knowledge.system_prompt_section()

    assert section.index('<cv_record file="alpha.md">') < section.index('<cv_record file="zeta.md">')
    # As written: retrieval lowercased its copy, and this one is read by a model.
    assert "Built FastAPI services." in section
    assert "Ran Kubernetes at Zeta." in section
    # The whole file, frontmatter included — summaries and tags are part of the CV.
    assert "title: Alpha" in section


async def test_full_context_leaves_the_system_prompt_out(corpus):
    knowledge = CagKnowledge(corpus)
    await knowledge.load()
    assert "You are the prompt" not in knowledge.system_prompt_section()


async def test_full_context_is_the_same_on_every_load(corpus):
    """The prompt cache keys on an unchanged prefix; two loads of one corpus
    must produce one section."""
    first, second = CagKnowledge(corpus), CagKnowledge(corpus)
    await first.load()
    await second.load()
    assert first.system_prompt_section() == second.system_prompt_section()


async def test_full_context_refuses_an_empty_corpus(tmp_path):
    with pytest.raises(RuntimeError, match="No CV records"):
        await CagKnowledge(tmp_path).load()


def test_full_context_unloaded_says_so_rather_than_answering_without_the_cv(corpus):
    with pytest.raises(RuntimeError, match="has not run"):
        CagKnowledge(corpus).system_prompt_section()


# --- the corpus and the prompt -----------------------------------------------


def test_the_scan_keeps_the_text_as_written(corpus):
    _records, bodies = scan(corpus)
    assert "Built FastAPI services." in bodies["alpha.md"]


def test_the_prompt_section_sits_between_the_prompt_and_the_date():
    """Stable first, changing last: the date moves daily, and only the tail
    after it should miss the cache."""
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)

    content = system_content("THE PROMPT", "THE CV", now=now)

    assert content.index("THE PROMPT") < content.index("THE CV") < content.index("24 December 2026")


def test_an_empty_section_adds_nothing():
    now = datetime(2026, 12, 24, tzinfo=timezone.utc)
    assert system_content("THE PROMPT", "", now=now) == system_content("THE PROMPT", now=now)


# --- a record whose frontmatter will not parse ---------------------------------

BROKEN = "---\ntitle: Contact: Michael\ntags: [contact\n---\nEmail: someone@example.test\n"


def test_an_unparseable_file_keeps_its_text_but_has_no_record(corpus):
    (corpus / "contact.md").write_text(BROKEN)

    records, bodies = scan(corpus)

    assert "contact.md" not in [record["file"] for record in records]
    assert "someone@example.test" in bodies["contact.md"]


async def test_full_context_still_shows_the_model_an_unparseable_file(corpus):
    """The instructions name contact.md; a stray colon in it must not leave
    the model quoting a record it was never given."""
    (corpus / "contact.md").write_text(BROKEN)
    knowledge = CagKnowledge(corpus)
    await knowledge.load()

    section = knowledge.system_prompt_section()

    assert '<cv_record file="contact.md">' in section
    assert "someone@example.test" in section


async def test_retrieval_does_not_list_an_unparseable_file(corpus):
    """Unchanged: search ranks records, and this file has none."""
    (corpus / "contact.md").write_text(BROKEN)
    knowledge = RagKnowledge(corpus)
    await knowledge.load()

    hits = await knowledge.search.search(query="someone@example.test")

    assert hits == []


async def test_full_context_refuses_a_corpus_with_text_but_no_records(tmp_path):
    """Bodies alone do not make a corpus: every file failing to parse is the
    wholesale failure the empty-corpus check exists for."""
    (tmp_path / "contact.md").write_text(BROKEN)
    with pytest.raises(RuntimeError, match="No CV records"):
        await CagKnowledge(tmp_path).load()
