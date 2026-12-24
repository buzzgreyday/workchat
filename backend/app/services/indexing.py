"""
Where the CV corpus comes from.

Reading the markdown is separate from using it. Both ways the chat knows the
CV start here — `knowledge/rag` ranks the records against a question,
`knowledge/cag` hands the model all of them — and so does the skills CLI,
which needs neither.

There is no build step and no artifact. The whole corpus is twenty files and
about 46 KB of markdown with no embeddings and no API calls behind it, so
scanning it costs milliseconds — which is why it happens in the process that
serves it rather than in a script someone has to remember to run.
"""

from pathlib import Path
from typing import Any

import frontmatter

from app.common.logging.logging import logger
from app.common.models import Record

# Not a record: it is the instruction given to the model, loaded separately by
# config.py, and indexing it would offer the hirer the prompt as a CV entry.
SYSTEM_PROMPT_NAME = "system-prompt.md"


def scan(resources_dir: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """
    Every record in the corpus, and the text of every file in it.

    The two are not the same set. `bodies` holds every file that could be
    read; `records` holds those whose frontmatter also parsed, since a record
    is its title, tags and summary. Retrieval ranks records, so a file without
    one cannot be found by search — it never could. Full context renders
    bodies, so the same file still reaches the model whole: a stray colon in
    `contact.md` would otherwise have left the model told to quote a contact
    record it did not have.

    Takes the directory rather than importing it, so the caller's own
    `RESOURCES_DIR` is what decides — which is what lets a test point one
    consumer at a fixture corpus without moving the module underneath it.

    The bodies are the **whole file**, frontmatter included, exactly as written.
    Whole, because the summaries, tags and skill_notes are part of what search
    matches on and what a model reads, and iedi.md's scope notes for helm and
    rancher exist nowhere else: warming these from `post.content` would quietly
    change what the corpus matches and invalidate every ranking measurement
    taken against it. As written, because lowercasing is matching's business:
    it was done here while search was the only reader, and the full-context
    mode would then have shown the model a CV with every name in lower case.

    A file that will not parse loses its record rather than stopping startup.
    One record with a stray colon in its frontmatter should not cost the other
    nineteen — but the name goes in the log, and both knowledge modes refuse to
    start with no records, so a directory that fails wholesale is still loud. A
    file that cannot be read at all is dropped from both, also logged.

    Order is `rglob`'s and deliberately not sorted: ranking ties break on record
    order, and the skills aggregation takes the first non-empty note it finds.
    Sorting would be defensible on its own, but it is a change to both of those
    and belongs in its own commit.
    """
    records: list[dict[str, Any]] = []
    bodies: dict[str, str] = {}

    for md_file in resources_dir.rglob("*.md"):
        if md_file.name == SYSTEM_PROMPT_NAME:
            continue
        rel_path = str(md_file.relative_to(resources_dir))
        try:
            # Read once: the same text yields the frontmatter and the haystack.
            # Explicit encoding because Path.read_text() would otherwise follow
            # the locale, while frontmatter.load() assumes utf-8 — a difference
            # that only shows up on someone else's machine.
            text = md_file.read_text(encoding="utf-8")
        except Exception:
            logger.exception("Skipped a CV file that could not be read", extra={"file": rel_path})
            continue
        bodies[rel_path] = text

        try:
            post = frontmatter.loads(text)
            # model_validate rather than Record(...): frontmatter's `get` is
            # typed as returning `object`, which cannot be passed to a typed
            # field without mypy objecting. Validation is the point anyway —
            # it is what turns a malformed record into a skip.
            record = Record.model_validate(
                {
                    "file": rel_path,
                    "type": post.get("type", "unknown"),
                    "title": post.get("title", md_file.stem),
                    "tags": post.get("tags", []),
                    "dates": post.get("dates"),
                    "summary": post.get("summary"),
                    "skill_notes": post.get("skill_notes", {}),
                }
            )
        except Exception:
            logger.exception(
                "A CV file would not parse: it has no record, but its text is kept",
                extra={"file": rel_path},
            )
            continue

        records.append(record.model_dump())

    return records, bodies