import { type Dispatch, type SetStateAction, useState } from "react";

import { collectionCount, IMAGE_LABEL, MEDIA_LABEL, videoLabel } from "@/lib/copy";
import { firstSlideOf, formatSeconds, isCollection, slidesOf, stillUrl } from "@/lib/media";
import type { MediaCollection, MediaItem, MediaListed } from "@/types/media";

import MediaViewer from "./MediaViewer";
import ViewFrame from "./ViewFrame";

/** How many stills a collection's row stacks: enough to read as several. */
const STACKED = 3;

type Open = Dispatch<SetStateAction<number | null>>;

interface MediaViewProps {
  listed: MediaListed[];
  /** Takes an item's question. Without it, the viewer offers none. */
  onAsk?: (question: string) => void;
}

/**
 * Pictures and videos in a reply: a row for each item or collection, with
 * what it shows written beside it, so a visitor knows what a tap is worth
 * before making it.
 *
 * A collection is one row however many items it holds, so a topic with
 * twenty pictures is no taller in the reply than one with a single picture.
 * The viewer holds every item the rows show, a collection's in its place, and
 * opens on the first of the row pressed.
 */
export default function MediaView({ listed, onAsk }: MediaViewProps) {
  const [opened, setOpened] = useState<number | null>(null);
  const slides = slidesOf(listed);

  return (
    <ViewFrame name={MEDIA_LABEL} scrolls={false}>
      <ul className="media-list">{listed.map(rowFor.bind(null, slides, setOpened))}</ul>
      {opened !== null && (
        <MediaViewer
          items={slides}
          start={opened}
          onClosed={setOpened.bind(null, null)}
          onAsk={onAsk}
        />
      )}
    </ViewFrame>
  );
}

/** A row; pressing it opens the viewer on what it shows. */
function rowFor(slides: MediaItem[], open: Open, entry: MediaListed) {
  return (
    <li key={entry.id}>
      <MediaRow entry={entry} onOpen={open.bind(null, firstSlideOf(slides, entry))} />
    </li>
  );
}

function MediaRow({ entry, onOpen }: { entry: MediaListed; onOpen: () => void }) {
  return (
    <button type="button" className="media-row" aria-haspopup="dialog" onClick={onOpen}>
      {isCollection(entry) ? <Stack collection={entry} /> : <Thumbnail item={entry} />}
      <span className="media-text">
        <span className="media-title">{entry.title}</span>
        <span className="media-description">{entry.description}</span>
        {isCollection(entry) && <span className="media-count">{countOf(entry)}</span>}
      </span>
    </button>
  );
}

/** The picture itself says nothing aloud: the words beside it already do. */
function Thumbnail({ item }: { item: MediaItem }) {
  const isVideo = item.kind === "video";

  return (
    <span className="media-thumbnail">
      <Still item={item} />
      {isVideo && <span className="media-play" aria-hidden="true" />}
      {isVideo && item.seconds !== null && (
        <span className="media-length" aria-hidden="true">
          {formatSeconds(item.seconds)}
        </span>
      )}
      <span className="visually-hidden">
        {isVideo ? videoLabel(item.seconds) : IMAGE_LABEL}
      </span>
    </span>
  );
}

/**
 * The first few stills, one behind another like cards in a hand. Silent: the
 * count beside it says what the stack only suggests. No play mark, since
 * pressing it opens a picture as often as a video.
 */
function Stack({ collection }: { collection: MediaCollection }) {
  const shown = collection.items.slice(0, STACKED).reverse();

  return (
    <span className="media-stack" aria-hidden="true">
      {shown.map(cardFor.bind(null, shown.length))}
    </span>
  );
}

/** Drawn back to front, so the first item ends up on top. */
function cardFor(count: number, item: MediaItem, place: number) {
  return (
    <span key={item.id} className="media-thumbnail" data-depth={count - 1 - place}>
      <Still item={item} />
    </span>
  );
}

function Still({ item }: { item: MediaItem }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- the embed has no Next to optimise it
    <img src={stillUrl(item)} alt="" loading="lazy" decoding="async" />
  );
}

function countOf(collection: MediaCollection): string {
  const videos = collection.items.filter(isVideo).length;

  return collectionCount(collection.items.length - videos, videos);
}

function isVideo(item: MediaItem): boolean {
  return item.kind === "video";
}
