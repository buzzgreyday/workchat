import { apiUrl } from "@/lib/api";
import type { MediaItem } from "@/types/media";

/**
 * The language of the fence a reply shows media with, one id per line. The
 * backend's half of this agreement is `MEDIA_LANGUAGE` in
 * backend/app/services/media/prompt.py.
 */
export const MEDIA_LANGUAGE = "media";

/** The model is asked for three at most. This is for when it forgets. */
const MAX_ITEMS = 4;

/** The ids in a media fence, each once. */
export function readMediaIds(text: string): string[] {
  const ids = text.split(/\s+/).filter(Boolean);

  return [...new Set(ids)];
}

/**
 * The items with these ids, in the order asked for. An id nobody knows is
 * skipped: the model may invent one, and the last line of a reply still being
 * written is half an id.
 */
export function pickMedia(all: MediaItem[], ids: string[]): MediaItem[] {
  const byId = new Map(all.map(keyById));

  return ids.map(byId.get, byId).filter(isItem).slice(0, MAX_ITEMS);
}

function isItem(item: MediaItem | undefined): item is MediaItem {
  return item !== undefined;
}

function keyById(item: MediaItem): [string, MediaItem] {
  return [item.id, item];
}

export function mediaUrl(path: string): string {
  return `${apiUrl()}${path}`;
}

/** The picture that stands for an item in a list: a video's still, or the image. */
export function stillUrl(item: MediaItem): string {
  return mediaUrl(item.poster_url ?? item.url);
}

/** 84 as 1:24. */
export function formatSeconds(seconds: number): string {
  const rest = String(seconds % 60).padStart(2, "0");

  return `${Math.floor(seconds / 60)}:${rest}`;
}
