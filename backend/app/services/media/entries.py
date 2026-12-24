"""
One item of a record's media file, `<record>.media.yaml`, as written.

Strict, and unlike `Record` refusing fields it does not know: a misspelt
`postr:` should be a line in the log, not a video with no still.
"""

import re
from pathlib import PurePath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MediaKind = Literal["image", "video"]

# What a browser shows by itself, and nothing that can carry a script: an SVG
# opened at its own address runs whatever is inside it, on the API's origin.
IMAGE_TYPES = {
    ".avif": "image/avif",
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}
CONTENT_TYPES = IMAGE_TYPES | VIDEO_TYPES

# A bare name, so an entry can only ever mean a file in the media folder:
# contact.md and the system prompt are one directory up.
_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# Lower case words joined by hyphens: easy for the model to copy exactly.
ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"

MAX_TITLE_CHARS = 80
MAX_DESCRIPTION_CHARS = 240
# The question is the label of a button in the viewer's bottom bar, where two
# lines fit, and then goes in the composer, which takes MAX_MESSAGE_CHARS.
MAX_QUESTION_CHARS = 80


class MediaEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # What the model writes to show it. Unique across the whole CV.
    id: str = Field(pattern=ID_PATTERN)
    file: str
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    # What a visitor who has seen it might ask next, offered in the viewer.
    # Written here, by whoever chose the picture: the model cannot see it, and
    # a question it made up could ask about something the picture is not of.
    # Without one, the viewer offers none.
    question: str | None = Field(default=None, min_length=1, max_length=MAX_QUESTION_CHARS)
    # For someone who cannot see it. The description stands in when left out.
    alt: str | None = None
    # The still a video shows until it is played. Required for one.
    poster: str | None = None
    # A video's length. Seconds, because YAML reads 1:24 as the number 84.
    seconds: int | None = Field(default=None, gt=0)

    @property
    def kind(self) -> MediaKind:
        return "video" if suffix_of(self.file) in VIDEO_TYPES else "image"

    @field_validator("file")
    @classmethod
    def file_is_shown_by_browsers(cls, name: str) -> str:
        return checked_name(name, CONTENT_TYPES)

    @field_validator("poster")
    @classmethod
    def poster_is_an_image(cls, name: str | None) -> str | None:
        return None if name is None else checked_name(name, IMAGE_TYPES)

    @model_validator(mode="after")
    def video_has_a_poster(self) -> "MediaEntry":
        if self.kind == "video" and self.poster is None:
            raise ValueError("a video needs a poster: the image shown until it is played")
        return self


class MediaCollection(BaseModel):
    """
    Items about one topic, shown as one row that opens on all of them.

    Written, not worked out: a record can hold two topics, and a group made up
    from file names would have no title, nothing to say and no question.
    """

    model_config = ConfigDict(extra="forbid")

    # What the model writes to show the whole topic. Shares the items' ids.
    collection: str = Field(pattern=ID_PATTERN)
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_CHARS)
    # Offered for any of its items that has no question of its own.
    question: str | None = Field(default=None, min_length=1, max_length=MAX_QUESTION_CHARS)
    # Two at least: a collection of one is an item with a longer name. An
    # item here is an item, so a collection cannot hold another.
    items: list[MediaEntry] = Field(min_length=2)

    @property
    def id(self) -> str:
        return self.collection

    @property
    def ids(self) -> list[str]:
        """Its own id and its items', each of which the model may write."""
        return [self.collection, *(item.id for item in self.items)]


def suffix_of(name: str) -> str:
    return PurePath(name).suffix.lower()


def content_type(name: str) -> str:
    """What a listed file is served as."""
    return CONTENT_TYPES[suffix_of(name)]


def checked_name(name: str, types: dict[str, str]) -> str:
    """`name`, if it is a bare file name of one of `types`."""
    if not _FILE_NAME.fullmatch(name):
        raise ValueError(f"{name!r} must be a plain file name in the media folder, not a path")
    if suffix_of(name) not in types:
        raise ValueError(f"{name!r} must be one of {', '.join(sorted(types))}")
    return name
