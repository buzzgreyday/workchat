/**
 * Whose CV this is.
 *
 * Server-only, and deliberately not `NEXT_PUBLIC_`. A public variable is
 * inlined into the browser bundle when `next build` runs, which would mean a
 * new name needs a new image; read on the server during dynamic rendering, the
 * same image serves any owner and a restart is enough to change one.
 *
 * Never import this from a `"use client"` module. Passing the result down as a
 * prop is fine — that crosses the boundary; an import would drag the module
 * into the bundle and put the build-time baking back.
 */

import { DEFAULT_OWNER, pronounsFor } from "./owner-defaults";
import type { Pronouns } from "./pronouns";

export interface Owner {
  name: string;
  pronouns: Pronouns;
  githubUrl: string;
  linkedinUrl: string;
  /** The owner's own site — where someone who came for the chat goes next. */
  websiteUrl: string;
}

/**
 * Unset and empty are different answers.
 *
 * Unset means "nothing was said", so the default stands. Empty means "I do not
 * have one" — an owner with no LinkedIn must get no LinkedIn link, not the
 * author's. Testing truthiness would collapse the two and quietly point a
 * stranger's header at someone else's profile.
 */
function configured(
  value: string | undefined,
  fallback: string,
): string {
  return value === undefined ? fallback : value;
}

export function readOwner(): Owner {
  return {
    name: configured(
      process.env.OWNER_NAME,
      DEFAULT_OWNER.name,
    ),
    pronouns: pronounsFor(
      process.env.OWNER_NAME,
      process.env.OWNER_PRONOUNS,
    ),
    githubUrl: configured(
      process.env.OWNER_GITHUB_URL,
      DEFAULT_OWNER.githubUrl,
    ),
    linkedinUrl: configured(
      process.env.OWNER_LINKEDIN_URL,
      DEFAULT_OWNER.linkedinUrl,
    ),
    websiteUrl: configured(
      process.env.OWNER_WEBSITE_URL,
      DEFAULT_OWNER.websiteUrl,
    ),
  };
}
