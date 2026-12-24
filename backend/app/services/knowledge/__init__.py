"""
How the chat knows the CV, chosen by `CV_KNOWLEDGE`.

```
knowledge/
├── contract.py   CVKnowledge — what the lifespan and the chat route depend on
├── rag/          retrieval: search tools over the index      CV_KNOWLEDGE=rag
└── cag/          full context: every record in the prompt    CV_KNOWLEDGE=cag (default)
```

This module is the one place that knows both modes exist. The two packages do
not import each other, the tool router does not know the CV is special, and
the chat turn is handed a prompt section and a list of tools without being
told where either came from. Adding a third mode is a package and a line in
`KNOWLEDGE_BY_MODE`.

The names `CV_KNOWLEDGE` accepts are `CV_KNOWLEDGE_MODES` in
`common/config.py`, which checks the setting when it is read — so a misspelt
mode stops the process there, like a misspelt reasoning effort. A test keeps
that list and this map in step.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from app.services.knowledge.cag import CagKnowledge
from app.services.knowledge.contract import CVKnowledge
from app.services.knowledge.rag import RagKnowledge

KNOWLEDGE_BY_MODE: Mapping[str, Callable[[Path], CVKnowledge]] = {
    RagKnowledge.mode: RagKnowledge,
    CagKnowledge.mode: CagKnowledge,
}


def build_knowledge(mode: str, resources_dir: Path) -> CVKnowledge:
    """The knowledge for `mode`, not yet loaded."""
    return KNOWLEDGE_BY_MODE[mode](resources_dir)


__all__ = ["KNOWLEDGE_BY_MODE", "CVKnowledge", "build_knowledge"]
