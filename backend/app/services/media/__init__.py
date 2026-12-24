"""
Pictures and videos a CV record can show.

```
media/
├── entries.py   MediaEntry, MediaCollection — what a record's media file says
├── library.py   MediaLibrary — every item and collection whose files are really there
└── prompt.py    what the model is told about them
```

A record lists its media in a file beside it, `<record>.media.yaml`, and the
files sit in `resources/media/`. The model chooses by id and never writes an address, so it
cannot send a visitor to a file, or a site, that nobody put here.

Separate from `services/knowledge`, which is how the model knows the CV's text:
both modes show media the same way, and neither package imports the other.
"""

from app.services.media.entries import content_type
from app.services.media.library import Listed, MediaGroup, MediaItem, MediaLibrary, load_media
from app.services.media.prompt import media_section

__all__ = ["Listed", "MediaGroup", "MediaItem", "MediaLibrary", "content_type", "load_media", "media_section"]
