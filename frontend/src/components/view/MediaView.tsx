import { type Dispatch, type SetStateAction, useState } from "react";

import { IMAGE_LABEL, MEDIA_LABEL, videoLabel } from "@/lib/copy";
import { formatSeconds, stillUrl } from "@/lib/media";
import type { MediaItem } from "@/types/media";

import MediaViewer from "./MediaViewer";
import ViewFrame from "./ViewFrame";

interface MediaViewProps {
  items: MediaItem[];
  /** Takes an item's question. Without it, the viewer offers none. */
  onAsk?: (question: string) => void;
}

/**
 * Pictures and videos in a reply: a row each, with what it shows written
 * beside it, so a visitor knows what a tap is worth before making it.
 */
export default function MediaView({ items, onAsk }: MediaViewProps) {
  const [opened, setOpened] = useState<number | null>(null);

  return (
    <ViewFrame name={MEDIA_LABEL} scrolls={false}>
      <ul className="media-list">
        {items.map(rowFor.bind(null, setOpened))}
      </ul>
      {opened !== null && (
        <MediaViewer
          items={items}
          start={opened}
          onClosed={setOpened.bind(null, null)}
          onAsk={onAsk}
        />
      )}
    </ViewFrame>
  );
}

/** An item's row; pressing it opens the viewer on that item. */
function rowFor(open: Dispatch<SetStateAction<number | null>>, item: MediaItem, index: number) {
  return (
    <li key={item.id}>
      <MediaRow item={item} onOpen={open.bind(null, index)} />
    </li>
  );
}

function MediaRow({ item, onOpen }: { item: MediaItem; onOpen: () => void }) {
  return (
    <button type="button" className="media-row" aria-haspopup="dialog" onClick={onOpen}>
      <Thumbnail item={item} />
      <span className="media-text">
        <span className="media-title">{item.title}</span>
        <span className="media-description">{item.description}</span>
      </span>
    </button>
  );
}

/** The picture itself says nothing aloud: the words beside it already do. */
function Thumbnail({ item }: { item: MediaItem }) {
  const isVideo = item.kind === "video";

  return (
    <span className="media-thumbnail">
      {/* eslint-disable-next-line @next/next/no-img-element -- the embed has no Next to optimise it */}
      <img src={stillUrl(item)} alt="" loading="lazy" decoding="async" />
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
