import type { Owner } from "./owner";
import { isPronouns, type Pronouns } from "./pronouns";

/**
 * Who this is, when nobody says otherwise.
 *
 * Split out of `owner.ts` so it can be read from the browser. That module
 * reads `process.env` at call time and must never reach a bundle; these are
 * string literals and can go anywhere. The embed needs them because it
 * has no server render to hand it an owner — the host page's attributes are
 * the only channel, and a page that sets none should still get a working chat
 * rather than an undefined name in the greeting.
 */
export const DEFAULT_OWNER: Owner = {
  name: "Michael",
  pronouns: "he",
  githubUrl: "https://github.com/buzzgreyday",
  linkedinUrl:
    "https://linkedin.com/in/michael-ringdal",
  websiteUrl: "https://mringdal.com",
};

/**
 * The pronouns to use, for a name and pronouns as somebody configured them.
 *
 * The default ones belong to the default name. Someone who gives a name and no
 * pronouns gets "they": a name does not say, and a wrong guess is worse.
 */
export function pronounsFor(
  name: string | null | undefined,
  pronouns: string | null | undefined,
): Pronouns {
  if (isPronouns(pronouns)) {
    return pronouns;
  }

  return name == null ? DEFAULT_OWNER.pronouns : "they";
}
