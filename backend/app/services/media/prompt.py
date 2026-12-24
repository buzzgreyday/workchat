"""
What the model is told about the media it can show.

A list of its own rather than the records' frontmatter, which the model may
also have read: this one holds only what really loaded, and it is there under
retrieval too, before any record is opened.
"""

from collections.abc import Sequence

from app.services.media.library import MediaItem

# The language of the fence the browser turns into pictures. The frontend's
# half of this agreement is `MEDIA_LANGUAGE` in frontend/src/lib/media.ts.
MEDIA_LANGUAGE = "media"

INSTRUCTIONS = (
    "You can show the visitor the pictures and videos listed below. Do it when one helps "
    "answer the question, above all when they ask what something looks like or to see it; "
    "most answers need none. To show some, write a fenced block after the text it belongs "
    f"to, with the language {MEDIA_LANGUAGE} and one id per line, three at most:\n\n"
    f"```{MEDIA_LANGUAGE}\nfirst-id\nsecond-id\n```\n\n"
    "The visitor sees each one's title and description there, so do not repeat them. Use "
    "only ids from this list, never in a sentence, and never write an image link. You "
    "cannot see the media yourself: claim nothing about one beyond its description. If "
    "nothing here shows what was asked for, say there is no picture of it."
)


def media_section(items: Sequence[MediaItem]) -> str:
    """The instructions and the list, or nothing when there is nothing to show."""
    if not items:
        return ""
    return "\n".join([INSTRUCTIONS, "", *map(_line, items)])


def _line(item: MediaItem) -> str:
    return f'- {item.id} ({item.kind}, from "{item.record}"): {item.title}. {item.description}'
