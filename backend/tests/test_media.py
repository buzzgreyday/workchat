"""
The pictures and videos a record can show: which entries count, what the model
is told of them, and that nothing else in the resources can be fetched.
"""
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from httpx import ASGITransport
from pydantic import ValidationError

from app.factory import create_app
from app.routes.chat import get_cv_section
from app.services.indexing import scan
from app.services.media import MediaLibrary, load_media, media_section
from app.services.media import MediaGroup, MediaItem
from app.services.media.entries import MediaCollection, MediaEntry
from app.services.media.library import _raw_entries

# The CV itself. The suite's own `RESOURCES_DIR` is a fixture (conftest.py).
REAL_RESOURCES = Path(__file__).parent.parent / "resources"

IMAGE = {"id": "phone", "file": "phone.webp", "title": "On a phone", "description": "A question answered."}
VIDEO = {"id": "demo", "file": "demo.mp4", "poster": "phone.webp", "title": "Demo", "description": "In use.", "seconds": 24}

RECORD = """---
title: The chat
type: project
---
Body.
"""

# Beside the record, as `chat.media.yaml`.
MEDIA = """\
- {id: phone, file: phone.webp, title: On a phone, description: A question answered., question: "How does it show code?"}
- {id: demo, file: demo.mp4, poster: phone.webp, title: Demo, description: In use., seconds: 24}
- {id: gone, file: gone.webp, title: Gone, description: No such file.}
- {id: phone, file: demo.mp4, poster: phone.webp, title: Again, description: An id used twice.}
- {id: typo, file: phone.webp, title: Typo, description: A field nobody reads., postr: x.webp}
- collection: screens
  title: On every screen
  description: The chat where it runs.
  question: How does it adapt?
  items:
    - {id: wide, file: wide.webp, title: Wide, description: On a laptop.}
    - {id: tall, file: phone.webp, title: Tall, description: On a phone., question: "Why so narrow?"}
- collection: broken
  title: Half there
  description: One file is missing.
  items:
    - {id: here, file: phone.webp, title: Here, description: Present.}
    - {id: missing, file: missing.webp, title: Missing, description: Absent.}
- collection: clash
  title: Takes a used id
  description: Its item is called phone.
  items:
    - {id: phone, file: phone.webp, title: Again, description: Taken.}
    - {id: fresh, file: phone.webp, title: Fresh, description: Free.}
"""


@pytest.fixture
def resources(tmp_path):
    (tmp_path / "media").mkdir()
    (tmp_path / "media" / "phone.webp").write_bytes(b"a picture")
    (tmp_path / "media" / "demo.mp4").write_bytes(b"0123456789")
    (tmp_path / "media" / "wide.webp").write_bytes(b"a wide picture")
    (tmp_path / "media" / "unlisted.webp").write_bytes(b"not mentioned")
    (tmp_path / "contact.md").write_text("PRIVATE")
    (tmp_path / "chat.md").write_text(RECORD)
    (tmp_path / "chat.media.yaml").write_text(MEDIA)
    return tmp_path


@pytest.fixture
def library(resources) -> MediaLibrary:
    return load_media(resources)


@pytest.fixture
async def browser(library):
    """A client of an app holding this library, and no session: none is needed."""
    app = create_app()
    app.state.media = library
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


# --- entries ------------------------------------------------------------------


@pytest.mark.parametrize("name", ["../contact.md", "../phone.webp", "a/b.webp", "/etc/x.png", ".hidden.png", "x.svg", "x.html", "x"])
def test_a_file_is_a_bare_name_of_a_kind_browsers_show(name):
    with pytest.raises(ValidationError):
        MediaEntry.model_validate(IMAGE | {"file": name})


def test_a_question_fits_on_the_viewer_button():
    assert MediaEntry.model_validate(IMAGE | {"question": "How does it show code?"}).question
    with pytest.raises(ValidationError, match="question"):
        MediaEntry.model_validate(IMAGE | {"question": "Why " * 21})


def test_a_video_needs_a_poster():
    without = {key: value for key, value in VIDEO.items() if key != "poster"}
    with pytest.raises(ValidationError, match="poster"):
        MediaEntry.model_validate(without)


# --- the library --------------------------------------------------------------


def test_a_wrong_entry_is_left_out_and_the_rest_kept(library):
    assert [entry.id for entry in library.listed] == ["phone", "demo", "screens"]


def test_an_item_carries_its_record_and_falls_back_to_its_description(library):
    phone, demo, _screens = library.listed
    assert (phone.kind, phone.record, phone.alt) == ("image", "The chat", "A question answered.")
    assert demo.kind == "video"
    assert demo.poster_url == phone.url


def test_a_question_is_offered_only_where_one_was_written(library):
    phone, demo, _screens = library.listed
    assert (phone.question, demo.question) == ("How does it show code?", None)


def test_replacing_a_file_changes_its_address(resources, library):
    (resources / "media" / "phone.webp").write_bytes(b"a newer picture")
    assert load_media(resources).listed[0].url != library.listed[0].url


def test_media_that_is_not_a_list_costs_only_that_record(resources):
    (resources / "another.md").write_text("---\ntitle: Another\n---\n")
    (resources / "another.media.yaml").write_text("phone.webp\n")
    assert [entry.id for entry in load_media(resources).listed] == ["phone", "demo", "screens"]


def test_media_with_no_record_beside_them_are_left_out(resources):
    (resources / "nobody.media.yaml").write_text("- {id: lone, file: phone.webp, title: Lone, description: No record.}\n")
    assert "lone" not in {entry.id for entry in load_media(resources).listed}


def test_media_are_not_cv_text(resources):
    """Every byte of a record is CV text, so the media live beside it, unread by the scan."""
    _records, bodies = scan(resources)
    assert sorted(bodies) == ["chat.md", "contact.md"]
    assert not any("phone.webp" in body for body in bodies.values())


def test_no_record_in_this_repository_lists_media_in_its_frontmatter():
    _records, bodies = scan(REAL_RESOURCES)
    assert [file for file, body in bodies.items() if "\nmedia:" in body.split("\n---", 2)[1]] == []


def test_a_link_out_of_the_media_folder_is_not_followed(resources):
    (resources / "media" / "notes.png").symlink_to(resources / "contact.md")
    (resources / "linked.md").write_text("---\ntitle: Linked\n---\n")
    (resources / "linked.media.yaml").write_text("- {id: notes, file: notes.png, title: Notes, description: A link.}\n")

    library = load_media(resources)
    assert "notes" not in {entry.id for entry in library.listed}
    assert library.file("notes.png") is None


def test_a_link_within_the_media_folder_is_followed(resources):
    (resources / "media" / "alias.webp").symlink_to(resources / "media" / "phone.webp")
    (resources / "linked.md").write_text("---\ntitle: Linked\n---\n")
    (resources / "linked.media.yaml").write_text("- {id: alias, file: alias.webp, title: Alias, description: A link.}\n")

    assert load_media(resources).file("alias.webp") == (resources / "media" / "phone.webp").resolve()


def test_a_collection_holds_its_items_and_lends_them_its_question(library):
    screens = library.listed[2]
    assert isinstance(screens, MediaGroup)
    assert (screens.kind, screens.record) == ("collection", "The chat")
    assert [(item.id, item.question) for item in screens.items] == [
        ("wide", "How does it adapt?"),
        ("tall", "Why so narrow?"),
    ]
    assert library.file("wide.webp") is not None


def test_a_collection_with_a_file_missing_is_left_out_whole(library):
    assert "here" not in {item.id for item in _all_items(library)}
    assert library.file("missing.webp") is None


def test_a_collection_of_one_is_refused():
    with pytest.raises(ValidationError):
        MediaCollection.model_validate({"collection": "one", "title": "T", "description": "D", "items": [IMAGE]})


def test_a_collection_cannot_hold_a_collection():
    inner = {"collection": "inner", "title": "T", "description": "D", "items": [IMAGE, IMAGE]}
    with pytest.raises(ValidationError):
        MediaCollection.model_validate({"collection": "outer", "title": "T", "description": "D", "items": [IMAGE, inner]})


def test_every_entry_in_this_repository_loads():
    """The server would leave a wrong one out and go on. Here it is a mistake."""
    written = list(_raw_entries(REAL_RESOURCES))
    assert len(load_media(REAL_RESOURCES).listed) == len(written)


def test_the_media_folder_holds_no_records(resources):
    records, _bodies = scan(resources)
    assert [record["file"] for record in records if "media" in record["file"]] == []


# --- the prompt ---------------------------------------------------------------


def test_the_model_is_told_the_ids_and_never_an_address(library):
    section = media_section(library.listed)
    assert '- demo (video, from "The chat"): Demo. In use.' in section
    assert "/media/" not in section


def test_a_collection_is_listed_with_its_items_under_it(library):
    section = media_section(library.listed)
    assert (
        '- screens (collection of 2, from "The chat"): On every screen. The chat where it runs.\n'
        "  - wide (image): Wide. On a laptop.\n"
        "  - tall (image): Tall. On a phone."
    ) in section


def test_nothing_to_show_says_nothing():
    assert media_section([]) == ""


def test_the_prompt_carries_the_cv_and_then_the_media(library):
    knowledge = SimpleNamespace(system_prompt_section=str)
    state = SimpleNamespace(cv_knowledge=knowledge, media=library)
    request = SimpleNamespace(app=SimpleNamespace(state=state))

    assert get_cv_section(request) == media_section(library.listed)

    knowledge.system_prompt_section = "THE CV".strip
    assert get_cv_section(request) == f"THE CV\n\n{media_section(library.listed)}"


# --- over HTTP ----------------------------------------------------------------


async def test_the_list_is_open_and_its_addresses_work(browser):
    items = (await browser.get("/media")).json()
    assert [item["id"] for item in items] == ["phone", "demo", "screens"]
    assert [item["id"] for item in items[2]["items"]] == ["wide", "tall"]

    response = await browser.get(items[0]["url"])
    assert response.content == b"a picture"
    assert response.headers["content-type"] == "image/webp"
    assert "immutable" in response.headers["cache-control"]


async def test_part_of_a_video_can_be_asked_for(browser):
    """Safari asks for bytes 0-1 first, and gives up on a server that sends it all."""
    response = await browser.get("/media/demo.mp4", headers={"Range": "bytes=0-1"})
    assert response.status_code == 206
    assert response.content == b"01"
    assert response.headers["content-range"] == "bytes 0-1/10"


@pytest.mark.parametrize("name", ["unlisted.webp", "../contact.md", "..%2Fcontact.md", "%2e%2e%2fcontact.md", "contact.md"])
async def test_nothing_else_is_served(browser, name):
    response = await browser.get(f"/media/{name}")
    assert response.status_code == 404
    assert b"PRIVATE" not in response.content


def _all_items(library: MediaLibrary) -> list[MediaItem]:
    """Every item, on its own or in a collection."""
    found: list[MediaItem] = []
    for entry in library.listed:
        found.extend(entry.items if isinstance(entry, MediaGroup) else [entry])
    return found
