import { apiUrl } from "@/lib/api";
import type { MediaListed } from "@/types/media";

class MediaService {
  /** The request, kept so a page of replies asks for the list once. */
  private listed: Promise<MediaListed[]> | null = null;

  /**
   * Everything the chat can show.
   *
   * Asked for when a reply first shows something, since most conversations
   * never do. A failure is forgotten, so the next reply asks again.
   */
  list(): Promise<MediaListed[]> {
    this.listed ??= fetchList().catch(this.forget.bind(this));

    return this.listed;
  }

  private forget(error: unknown): never {
    this.listed = null;
    throw error;
  }
}

// Plain `fetch`: the list is public, like the files, which an <img> could not
// send a token for.
async function fetchList(): Promise<MediaListed[]> {
  const response = await fetch(`${apiUrl()}/media`);

  if (!response.ok) {
    throw new Error(`Server returned ${response.status}`);
  }

  return response.json();
}

export const mediaService = new MediaService();
