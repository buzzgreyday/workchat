"""
The CV's pictures and videos: the list, and the files.

No token on either. An `<img>` cannot send one, and everything here is in a
public repository already.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.services.media import Listed, MediaLibrary, content_type

router = APIRouter(prefix="/media", tags=["Media"])

# For good: the address carries the file's version (`library._url`).
CACHE_FOREVER = "public, max-age=31536000, immutable"


def get_media_library(request: Request) -> MediaLibrary:
    """The library the lifespan loaded, shared by every request."""
    library: MediaLibrary = request.app.state.media
    return library


@router.get("", summary="List the media the chat can show")
async def list_media(library: MediaLibrary = Depends(get_media_library)) -> list[Listed]:
    """Items, and collections holding items, told apart by `kind`."""
    return library.listed


@router.get("/{name}", response_class=FileResponse, summary="One media file")
async def media_file(name: str, library: MediaLibrary = Depends(get_media_library)) -> FileResponse:
    """
    The file, or the part of it asked for.

    `FileResponse` answers Range requests, without which Safari plays no video.
    """
    path = library.file(name)
    if path is None:
        raise HTTPException(status_code=404, detail="No such media.")
    return FileResponse(
        path,
        media_type=content_type(name),
        headers={"Cache-Control": CACHE_FOREVER},
    )
