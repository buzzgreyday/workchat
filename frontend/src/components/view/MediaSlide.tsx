import { useEffect, useRef } from "react";

import { mediaUrl, stillUrl } from "@/lib/media";
import type { MediaItem } from "@/types/media";

interface MediaSlideProps {
  item: MediaItem;
  /** Whether it is the one on screen. */
  showing: boolean;
  /** Whether it is the one the visitor pressed to get here. */
  opened: boolean;
}

/** One picture or video in the viewer, as large as the window lets it be. */
export default function MediaSlide({ item, showing, opened }: MediaSlideProps) {
  return (
    // Out of reach while it is off screen, so Tab does not scroll to it.
    <div className="media-slide" inert={!showing}>
      {item.kind === "video" ? (
        <Video item={item} showing={showing} opened={opened} />
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- the embed has no Next to optimise it
        <img src={mediaUrl(item.url)} alt={item.alt} loading="lazy" decoding="async" />
      )}
    </div>
  );
}

/**
 * Plays at once if it is what the visitor pressed, which had a play mark on
 * it, and stops when swiped away. Nothing is fetched for one that is only
 * next to it.
 *
 * The one on screen loads its metadata even when it does not play. Without
 * it, Chrome lays its controls out for a video it knows no size or length of:
 * reached with the arrows, the bar stopped short of the right edge and read
 * "0" for "0:00". The first few kilobytes are what it takes.
 */
function Video({ item, showing, opened }: MediaSlideProps) {
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => pauseOffScreen(video.current, showing), [showing]);

  return (
    <video
      ref={video}
      src={mediaUrl(item.url)}
      poster={stillUrl(item)}
      aria-label={item.alt}
      preload={showing ? "metadata" : "none"}
      controls
      playsInline
      autoPlay={opened}
    />
  );
}

/** Swiped away, it stops: a video playing where nobody sees it is noise. */
function pauseOffScreen(video: HTMLVideoElement | null, showing: boolean) {
  if (!showing) {
    video?.pause();
  }
}
