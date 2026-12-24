"use client";

import { useEffect, useState } from "react";

import { pickMedia } from "@/lib/media";
import { mediaService } from "@/services/media.service";
import type { MediaListed } from "@/types/media";

const NOTHING: MediaListed[] = [];

/** What these ids name. Empty until the list arrives, and if it never does. */
export function useMedia(ids: string[]): MediaListed[] {
  const [all, setAll] = useState(NOTHING);

  useEffect(() => {
    // A reply without its pictures is still an answer, so nothing is said.
    mediaService.list().then(setAll, console.error);
  }, []);

  return pickMedia(all, ids);
}
