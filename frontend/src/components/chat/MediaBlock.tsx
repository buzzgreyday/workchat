import MediaView from "@/components/view/MediaView";
import { useMedia } from "@/hooks/useMedia";
import { readMediaIds, slidesOf } from "@/lib/media";
import type { MediaItem } from "@/types/media";

import { useControls } from "./ChatProvider";

/**
 * A media fence in a reply. The view shows items and knows nothing of the
 * chat; this is where the two meet.
 */
export default function MediaBlock({ text }: { text: string }) {
  const { disabled, input, setInput } = useControls();
  const items = useMedia(readMediaIds(text));

  if (items.length === 0) {
    return null;
  }

  // Not offered when there is no asking, nor over something half typed, which
  // it would replace. A question from here before may be swapped for another.
  const canAsk = !disabled && (input === "" || slidesOf(items).map(questionOf).includes(input));

  return <MediaView listed={items} onAsk={canAsk ? setInput : undefined} />;
}

function questionOf(item: MediaItem): string | null {
  return item.question;
}
