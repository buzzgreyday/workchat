"""
Pictures and videos a CV record can show.

```
media/
├── entries.py   MediaEntry — what a record's frontmatter says about a file
├── library.py   MediaLibrary — every entry whose file is really there
└── prompt.py    what the model is told about them
```

A record lists its media in frontmatter and the files sit in
`resources/media/`. The model chooses by id and never writes an address, so it
cannot send a visitor to a file, or a site, that nobody put here.

Separate from `services/knowledge`, which is how the model knows the CV's text:
both modes show media the same way, and neither package imports the other.
"""

from app.services.media.entries import content_type
from app.services.media.library import MediaItem, MediaLibrary, load_media
from app.services.media.prompt import media_section

__all__ = ["MediaItem", "MediaLibrary", "content_type", "load_media", "media_section"]
