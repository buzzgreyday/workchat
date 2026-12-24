"""
Every picture and video the chat can show, read once at startup.

An entry that is wrong — a misspelt field, a file that is not there, an id used
twice — is logged and left out, and the rest go on. A missing picture is not
worth refusing to start for, unlike a missing CV. `tests/test_media.py` holds
the entries in this repository to more: there, one that would be left out fails.
"""

import hashlib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import frontmatter
from pydantic import BaseModel

from app.common.logging.logging import logger
from app.services.indexing import scan
from app.services.media.entries import MediaEntry, MediaKind

MEDIA_DIR_NAME = "media"

# Enough of a hash to tell two versions of one file apart.
_VERSION_CHARS = 12


class MediaItem(BaseModel):
    """An item as the browser is told of it. Addresses are relative to the API."""

    id: str
    kind: MediaKind
    url: str
    poster_url: str | None
    title: str
    description: str
    alt: str
    seconds: int | None
    # The question the viewer offers about it, or None for no offer.
    question: str | None
    # The title of the record it belongs to.
    record: str


class MediaLibrary:
    """What can be shown, and the files behind it."""

    def __init__(self, items: list[MediaItem], files: Mapping[str, Path]) -> None:
        self.items = items
        self._files = files

    def file(self, name: str) -> Path | None:
        """
        The file an address names, or None.

        Looked up, never joined onto a directory: a file no entry mentions is
        not served even from the media folder, and no name can climb out of it.
        """
        return self._files.get(name)


def load_media(resources_dir: Path) -> MediaLibrary:
    media_dir = resources_dir / MEDIA_DIR_NAME
    items: dict[str, MediaItem] = {}
    files: dict[str, Path] = {}

    for record, raw in _raw_entries(resources_dir):
        try:
            entry = MediaEntry.model_validate(raw)
            if entry.id in items:
                raise ValueError(f"the id {entry.id!r} is already taken")
            found = _files_of(entry, media_dir)
        except (ValueError, OSError):
            logger.exception("Left out a media entry", extra={"record": record, "entry": raw})
            continue
        items[entry.id] = _item(entry, record, found)
        files.update(found)

    logger.info("Loaded the CV's media", extra={"count": len(items)})
    return MediaLibrary(list(items.values()), files)


def _raw_entries(resources_dir: Path) -> Iterator[tuple[str, Any]]:
    """
    Each entry as written, with its record's title.

    In file-name order, so the prompt section built from them is the same on
    every start and the provider's cache keeps it.
    """
    _records, bodies = scan(resources_dir)
    for file in sorted(bodies):
        try:
            post = frontmatter.loads(bodies[file])
        except Exception:
            # Already logged by the scan, which keeps the text without a record.
            continue
        entries = post.get("media") or []
        if not isinstance(entries, list):
            logger.error("Left out a record's media: it is not a list", extra={"record": file})
            continue
        for entry in entries:
            yield str(post.get("title", file)), entry


def _files_of(entry: MediaEntry, media_dir: Path) -> dict[str, Path]:
    """The entry's files by name. Raises when one is missing."""
    names = [name for name in (entry.file, entry.poster) if name is not None]
    return {name: (media_dir / name).resolve(strict=True) for name in names}


def _item(entry: MediaEntry, record: str, files: Mapping[str, Path]) -> MediaItem:
    return MediaItem(
        id=entry.id,
        kind=entry.kind,
        url=_url(entry.file, files),
        poster_url=_url(entry.poster, files) if entry.poster else None,
        title=entry.title,
        description=entry.description,
        alt=entry.alt or entry.description,
        seconds=entry.seconds,
        question=entry.question,
        record=record,
    )


def _url(name: str, files: Mapping[str, Path]) -> str:
    """
    An address that changes when the file does.

    Browsers are told to keep a file for a year, so replacing a screenshot
    under its old name has to give it a new address.
    """
    with files[name].open("rb") as file:
        version = hashlib.file_digest(file, "sha256").hexdigest()[:_VERSION_CHARS]
    return f"/media/{name}?v={version}"
