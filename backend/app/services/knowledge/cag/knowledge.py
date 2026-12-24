"""
Full context: every CV record in the system prompt, kept by the prompt cache.

Cache-augmented generation, and the default mode. The corpus is about 55 KB
of markdown — some fourteen thousand tokens — which fits a long-context model
many times over, so rather than give the model tools to find the right record,
it is given all of them. Retrieval's failure mode is a search that missed: the model asked for
"server-side", the record said "backend", and the hirer was told the CV is
silent. Here there is no search to miss.

What keeps it affordable is the provider's prompt cache, which keys on an
unchanged prefix. So the section is built once at startup and never varies:
the records go in file-name order, not the scan's, which follows the
filesystem and could reorder them between two deploys of the same corpus and
cost a cache miss on every first call. The date the prompt ends with comes
after this section, so a new day changes only the tail.

The model this mode defaults to (`CAG_MODEL` in `common/config.py`) is chosen
there, not here: this package says what the model reads, not which model reads
it.
"""

import asyncio
from collections.abc import Mapping
from pathlib import Path

from app.common.logging.logging import logger
from app.services.indexing import scan
from app.services.tools.router import ToolServer

MODE = "cag"
CONTACT_FILE = "contact.md"

INSTRUCTIONS = (
    "Every record of the CV follows, in full, each between <cv_record> tags. Answer "
    "questions about the person it belongs to from these records, even one that looks "
    "general. Read every record that could bear on the question before answering — a "
    "summary says what a record is about, and the answer to a specific question is in "
    "its body. Nothing about the CV exists outside these records: if none of them covers "
    "something, say so plainly rather than inferring. For contact details, give exactly "
    f"what {CONTACT_FILE} says; never invent any."
)
"""
The same steering retrieval's tools carry (`rag/cv_entries.py`), said for a
model that has the records rather than a way to look them up. It lives here
rather than in the system prompt for the same reason as theirs: the prompt is
not in the repository, and this text has to change with the mode it describes.
"""


def render_corpus(bodies: Mapping[str, str]) -> str:
    """
    The instructions, then every file whole, in file-name order.

    From the bodies rather than the records, so a file whose frontmatter would
    not parse is still shown, frontmatter and all. A model reads a stray colon
    without trouble; a parser does not.
    """
    records = "\n\n".join(
        f'<cv_record file="{file}">\n{bodies[file].strip()}\n</cv_record>' for file in sorted(bodies)
    )
    return f"{INSTRUCTIONS}\n\n{records}"


class CagKnowledge:
    """The CV as one fixed section of the system prompt. Offers the model no tools."""

    mode = MODE

    def __init__(self, resources_dir: Path) -> None:
        self._resources_dir = resources_dir.resolve()
        self._section: str | None = None

    async def load(self) -> None:
        records, bodies = await asyncio.to_thread(scan, self._resources_dir)
        if not records:
            raise RuntimeError(f"No CV records found under {self._resources_dir}")
        self._section = render_corpus(bodies)
        logger.info(
            "Put the whole CV in the system prompt",
            extra={"records": len(records), "chars": len(self._section)},
        )

    def tool_servers(self) -> tuple[ToolServer, ...]:
        return ()

    def system_prompt_section(self) -> str:
        # No lazy load, unlike retrieval's index: this is read on every turn,
        # synchronously, and a turn that quietly ran without the CV would deny
        # everything. A missing load is a wiring mistake and should say so.
        if self._section is None:
            raise RuntimeError("CagKnowledge.load() has not run; the lifespan loads it before serving")
        return self._section
