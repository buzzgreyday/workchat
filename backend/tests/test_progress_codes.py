"""
The progress codes a tool may announce, against the ones the frontend has
words for. The frontend drops a code it does not know, so the two lists
drifting apart would leave a hirer's progress line standing still.
"""
import re

from app.common.config import BACKEND_DIR
from app.services.tools import PROGRESS_CODES

SSE_TYPES = BACKEND_DIR.parent / "frontend" / "src" / "types" / "sse.ts"


def test_every_tool_progress_code_has_words_in_the_frontend():
    declared = re.search(r"PROGRESS_CODES = \[(.*?)\] as const", SSE_TYPES.read_text(), re.S)
    assert declared, f"PROGRESS_CODES not found in {SSE_TYPES}"
    frontend = set(re.findall(r'"([a-z_]+)"', declared.group(1)))
    assert PROGRESS_CODES <= frontend
