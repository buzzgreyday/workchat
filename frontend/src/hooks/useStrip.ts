"use client";

import { type UIEvent, useCallback, useLayoutEffect, useRef, useState } from "react";

/**
 * A row of slides, one screen each, moved by scrolling.
 *
 * The browser's own scrolling and snapping do the work, so a finger swipes it
 * as it swipes anything else, and which slide is showing is read back from
 * where the scrolling is. Buttons and keys scroll it too, so there is one
 * answer to "which one is this" and not two that can disagree.
 */
export function useStrip(start: number, count: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [index, setIndex] = useState(start);

  // At once, before the first paint: it opens on a slide, not on the way to it.
  useLayoutEffect(() => {
    scrollToSlide(ref.current, start, "instant");
  }, [start]);

  const onScroll = useCallback((event: UIEvent<HTMLDivElement>) => {
    setIndex(slideShowing(event.currentTarget));
  }, []);

  const goTo = useCallback((next: number) => scrollWithin(ref.current, next, count), [count]);

  return { ref, index, onScroll, goTo };
}

/**
 * To slide `next`, if there is one. "auto" leaves smooth or not to the
 * stylesheet, which knows whether the visitor asked for less motion.
 */
function scrollWithin(strip: HTMLElement | null, next: number, count: number) {
  if (next >= 0 && next < count) {
    scrollToSlide(strip, next, "auto");
  }
}

function scrollToSlide(strip: HTMLElement | null, index: number, behavior: ScrollBehavior) {
  strip?.scrollTo({ left: index * strip.clientWidth, behavior });
}

function slideShowing(strip: HTMLElement): number {
  return Math.round(strip.scrollLeft / strip.clientWidth);
}
