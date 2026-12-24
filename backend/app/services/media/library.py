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
from typing import Any, Literal

import frontmatter
from pydantic import BaseModel

from app.common.logging.logging import logger
from app.services.indexing import scan
from app.services.media.entries import MediaCollection, MediaEntry, MediaKind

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
    # The question the viewer offers about it, or None for no offer. An item in
    # a collection without one of its own has the collection's.
    question: str | None
    # The title of the record it belongs to.
    record: str


class MediaGroup(BaseModel):
    """A collection as the browser is told of it: one row, opening on all of its items."""

    id: str
    kind: Literal["collection"] = "collection"
    title: str
    description: str
    question: str | None
    record: str
    items: list[MediaItem]


Listed = MediaItem | MediaGroup


class MediaLibrary:
    """What can be shown, and the files behind it."""

    def __init__(self, listed: list[Listed], files: Mapping[str, Path]) -> None:
        # Items and collections, in the order the records list them.
        self.listed = listed
        self._files = files

    def file(self, name: str) -> Path | None:
        """
        The file an address names, or None.

        Looked up, never joined onto a directory: a file no entry mentions is
        not served even from the media folder, and no name can climb out of it.
        """
        return self._files.get(name)


def load_media(resources_dir: Path) -> MediaLibrary:
    loader = _Loader(resources_dir / MEDIA_DIR_NAME)
    for record, raw in _raw_entries(resources_dir):
        loader.add(record, raw)

    logger.info("Loaded the CV's media", extra={"count": len(loader.listed)})
    return MediaLibrary(loader.listed, loader.files)


class _Loader:
    """
    Takes entries one at a time, keeping those that are right.

    A collection is kept whole or not at all: shown with a picture missing, its
    count and its title would describe something the visitor does not get.
    """

    def __init__(self, media_dir: Path) -> None:
        self.media_dir = media_dir
        self.listed: list[Listed] = []
        self.files: dict[str, Path] = {}
        self._taken: set[str] = set()

    def add(self, record: str, raw: Any) -> None:
        try:
            listed, found, ids = self._read(record, raw)
        except (ValueError, OSError):
            logger.exception("Left out a media entry", extra={"record": record, "entry": raw})
            return
        self.listed.append(listed)
        self.files.update(found)
        self._taken.update(ids)

    def _read(self, record: str, raw: Any) -> tuple[Listed, dict[str, Path], list[str]]:
        """The entry as listed, its files and its ids. Raises when it is wrong."""
        if isinstance(raw, dict) and "collection" in raw:
            collection = MediaCollection.model_validate(raw)
            self._check_free(collection.ids)
            found = self._files_of_all(collection.items)
            return _group(collection, record, found), found, collection.ids

        entry = MediaEntry.model_validate(raw)
        self._check_free([entry.id])
        found = _files_of(entry, self.media_dir)
        return _item(entry, record, found, entry.question), found, [entry.id]

    def _check_free(self, ids: list[str]) -> None:
        if len(set(ids)) < len(ids):
            raise ValueError(f"an id is used twice in {ids}")
        if taken := self._taken.intersection(ids):
            raise ValueError(f"the ids {sorted(taken)} are already taken")

    def _files_of_all(self, entries: list[MediaEntry]) -> dict[str, Path]:
        found: dict[str, Path] = {}
        for entry in entries:
            found.update(_files_of(entry, self.media_dir))
        return found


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


def _item(entry: MediaEntry, record: str, files: Mapping[str, Path], question: str | None) -> MediaItem:
    return MediaItem(
        id=entry.id,
        kind=entry.kind,
        url=_url(entry.file, files),
        poster_url=_url(entry.poster, files) if entry.poster else None,
        title=entry.title,
        description=entry.description,
        alt=entry.alt or entry.description,
        seconds=entry.seconds,
        question=question,
        record=record,
    )


def _group(collection: MediaCollection, record: str, files: Mapping[str, Path]) -> MediaGroup:
    return MediaGroup(
        id=collection.id,
        title=collection.title,
        description=collection.description,
        question=collection.question,
        record=record,
        items=[
            _item(entry, record, files, entry.question or collection.question)
            for entry in collection.items
        ],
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
