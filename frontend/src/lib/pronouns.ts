/** How someone is referred to: the subject form, which names the set. */
export type Pronouns = "he" | "she" | "they";

const POSSESSIVE: Record<Pronouns, string> = {
  he: "his",
  she: "her",
  they: "their",
};

export function possessive(pronouns: Pronouns): string {
  return POSSESSIVE[pronouns];
}

export function isPronouns(value: string | null | undefined): value is Pronouns {
  return value != null && Object.hasOwn(POSSESSIVE, value);
}
