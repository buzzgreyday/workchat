import { apiUrl } from "@/lib/api";
import type { MediaCollection, MediaItem, MediaListed } from "@/types/media";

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
 * What these ids name, in the order asked for: an item, or a collection. An
 * item inside a collection can be named alone. An id nobody knows is skipped:
 * the model may invent one, and the last line of a reply still being written
 * is half an id.
 */
export function pickMedia(all: MediaListed[], ids: string[]): MediaListed[] {
  const byId = new Map(all.flatMap(namedIn));

  return ids.map(byId.get, byId).filter(isListed).slice(0, MAX_ITEMS);
}

/** Everything one listed entry lets an id name: itself, and a collection's items. */
function namedIn(entry: MediaListed): [string, MediaListed][] {
  const own: [string, MediaListed] = [entry.id, entry];

  return isCollection(entry) ? [own, ...entry.items.map(keyById)] : [own];
}

function keyById(item: MediaItem): [string, MediaListed] {
  return [item.id, item];
}

function isListed(entry: MediaListed | undefined): entry is MediaListed {
  return entry !== undefined;
}

export function isCollection(entry: MediaListed): entry is MediaCollection {
  return entry.kind === "collection";
}

/**
 * The viewer's slides: every item the rows show, a collection's in its place,
 * each once. A model that names a collection and one of its items as well
 * gets two rows, but the item is not shown twice in a row of slides.
 */
export function slidesOf(listed: MediaListed[]): MediaItem[] {
  const byId = new Map(listed.flatMap(itemsOf).map(keyItemById));

  return [...byId.values()];
}

/** Where the viewer opens for a row: on its item, or its collection's first. */
export function firstSlideOf(slides: MediaItem[], entry: MediaListed): number {
  return slides.map(idOf).indexOf(itemsOf(entry)[0]?.id ?? "");
}

export function itemsOf(entry: MediaListed): MediaItem[] {
  return isCollection(entry) ? entry.items : [entry];
}

function keyItemById(item: MediaItem): [string, MediaItem] {
  return [item.id, item];
}

function idOf(item: MediaItem): string {
  return item.id;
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
