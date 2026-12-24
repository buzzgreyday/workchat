"""
What the model is told about the media it can show.

A list of its own, the only place the model hears of media: they are kept out
of the records, which are CV text (`library.py`). It holds only what really
loaded, and it is there under retrieval too, before any record is opened.
"""

from collections.abc import Sequence
from itertools import chain

from app.services.media.library import Listed, MediaItem

# The language of the fence the browser turns into pictures. The frontend's
# half of this agreement is `MEDIA_LANGUAGE` in frontend/src/lib/media.ts.
MEDIA_LANGUAGE = "media"

INSTRUCTIONS = (
    "You can show the visitor the pictures and videos listed below. Do it when one helps "
    "answer the question, above all when they ask what something looks like or to see it; "
    "most answers need none. To show some, write a fenced block after the text it belongs "
    f"to, with the language {MEDIA_LANGUAGE} and one id per line, three at most:\n\n"
    f"```{MEDIA_LANGUAGE}\nfirst-id\nsecond-id\n```\n\n"
    "A collection is several items on one topic, shown as one: write its id to show the "
    "topic, or the id of an item in it when that one item is the answer. Either counts as "
    "one of the three. Never write a collection's id and one of its items' together. "
    "The visitor sees each one's title and description there, so do not repeat them. Use "
    "only ids from this list, never in a sentence, and never write an image link. You "
    "cannot see the media yourself: claim nothing about one beyond its description. If "
    "nothing here shows what was asked for, say there is no picture of it."
)


def media_section(listed: Sequence[Listed]) -> str:
    """The instructions and the list, or nothing when there is nothing to show."""
    if not listed:
        return ""
    return "\n".join([INSTRUCTIONS, "", *chain.from_iterable(map(_lines, listed))])


def _lines(entry: Listed) -> list[str]:
    """An item's line, or a collection's with its items' under it."""
    if isinstance(entry, MediaItem):
        return [_line(entry)]
    head = f'- {entry.id} (collection of {len(entry.items)}, from "{entry.record}"): {entry.title}. {entry.description}'
    return [head, *(f"  {_line(item, with_record=False)}" for item in entry.items)]


def _line(item: MediaItem, with_record: bool = True) -> str:
    source = f', from "{item.record}"' if with_record else ""
    return f"- {item.id} ({item.kind}{source}): {item.title}. {item.description}"
