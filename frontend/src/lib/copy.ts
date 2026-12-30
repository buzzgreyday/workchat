/**
 * Everything this app says to a person, in one file.
 *
 * Not a filing preference. These strings were interleaved with fetch
 * orchestration in a 462-line hook, so changing what the page says to someone
 * whose link has expired meant reading streaming code to find it — and nobody
 * could read them all at once to check they sound like one voice. Nothing here
 * imports anything, which is the point: it is a script, not logic.
 */

export const SPENT_LINK_MESSAGE =
  "This chat link has already been used, so I can't start a new session with it. " +
  "Links are single use — ask for a fresh one and I'll pick up from there.";

export const BROKEN_LINK_MESSAGE =
  "I couldn't open a session from this link. It may have expired. " +
  "Ask for a fresh one and we can get started.";

export const OUT_OF_QUESTIONS_MESSAGE =
  "That's all the questions on this link — you've used them up. " +
  "Ask for a new link if there's more you'd like to know.";

export const SESSION_ENDED_MESSAGE =
  "This session has ended, so I can't answer that one. " +
  "Ask for a fresh link and we can carry on.";

export const LINK_EXPIRED_MESSAGE =
  "This link has expired, so I can't answer that one. " +
  "Ask for a fresh one and we can carry on.";

export const GENERIC_FAILURE_MESSAGE =
  "Something went wrong answering that — it's not you. Try again in a moment.";

/**
 * The button under a reply that failed. Says what it costs because someone with
 * few questions left would otherwise think twice: the question is paid for
 * already, and asking it again by retyping would pay for it a second time.
 */
export const RETRY = "Try again — it won't cost a second question";

export const RETRIES_SPENT_MESSAGE =
  "I've tried that one as many times as I can, and it's still not working. " +
  "Give it a little while before asking again.";

/**
 * The questions offered under the greeting, first to last: how he works, how
 * good he is, and whether he fits. Each spends one of a visitor's few
 * questions, so each has to be answered well. They are in the eval set too
 * (backend/tests/evals/questions.json), and a test fails if one is not:
 * change a question here and there together.
 *
 * `their` is the owner's "his", "her" or "their". Only that form, since it
 * leaves the verbs alone: "he works" and "they work" would need two sentences.
 */
export function starterQuestions(owner: string, their: string): string[] {
  return [
    `What problem has ${owner} solved that shows ${their} way of working?`,
    `What is ${owner} strongest at, and where is ${their} experience still growing?`,
    `What is ${owner} looking for next?`,
  ];
}
export const STARTERS_LABEL = "Questions to start with";

/** The buttons on code in a reply, and what the copy button says it did. */
export const CODE_COPY = "Copy code";
export const CODE_COPIED = "Copied";
export const CODE_COPY_FAILED = "Couldn't copy — select the code instead";
export const CODE_WRAP = "Wrap long lines";
export const SHOW_FEWER_LINES = "Show fewer lines";

export function showAllLines(count: number): string {
  return `Show all ${count} lines`;
}

/** Pictures and videos in a reply, and the viewer they open in. */
export const MEDIA_LABEL = "Pictures and videos";
export const IMAGE_LABEL = "Picture";
/** Read before an item's question, which is the button's visible words. */
export const ASK = "Ask: ";
export const CLOSE = "Close";
export const PREVIOUS = "Previous";
export const NEXT = "Next";

export function videoLabel(seconds: number | null): string {
  return seconds === null ? "Video" : `Video, ${seconds} seconds`;
}

/** What a collection holds, as its row says it: "3 pictures · 1 video". */
export function collectionCount(pictures: number, videos: number): string {
  const parts = [counted(pictures, "picture"), counted(videos, "video")];

  return parts.filter(Boolean).join(" · ");
}

function counted(count: number, noun: string): string {
  if (count === 0) {
    return "";
  }

  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

export function position(place: number, count: number): string {
  return `${place} of ${count}`;
}

export function fromRecord(title: string): string {
  return `From: ${title}`;
}

/**
 * What a reply is waiting on, in place of the typing dots. The keys are the
 * codes the server sends (`types/sse.ts`), and "sending", which is this page's
 * own: auth and the spend finish before the stream opens, so nothing can say
 * anything until they have.
 */
export const PROGRESS = {
  sending: "Sending…",
  preprocessing: "Reading your question…",
  composing: "Thinking…",
  knowledge_lookup: "Searching the CV…",
  code_lookup: "Reading the code on GitHub…",
  stats_lookup: "Counting up the GitHub numbers…",
} as const;

export const NO_LINK_MESSAGE =
  "You'll need the chat link you were sent to start a session. " +
  "If you had one open, it may just have timed out — ask for a new link.";

// --- guest trials ------------------------------------------------------------

/**
 * The no-link greeting while a trial is on offer: an invitation first, and
 * only then the aside for someone who has a link.
 */
export function noLinkTrialMessage(owner: string): string {
  return (
    `Want to chat? Try me! Ask me a few questions about ${owner}'s work.\n\n` +
    "If you were sent a link, open that instead — it comes with more."
  );
}

// The messages that send a guest onward also name `owner`, whose CV this is —
// the name the chat shows in its header (OWNER_NAME, or the embed's
// `owner-name`, "Michael" by default). Functions for that reason only.

export function trialUsedMessage(owner: string): string {
  return (
    "You've already had today's trial from this connection. " +
    `Ask for a link, or ask ${owner}, if there's more you'd like to know.`
  );
}

export function trialTriedMessage(owner: string): string {
  return (
    "You've had a trial in this browser recently. " +
    `Ask for a link for more questions, or ask ${owner}, if there's more you'd like to know.`
  );
}

export function trialGoneMessage(owner: string): string {
  return (
    "Today's trials have all been taken. " +
    `Try again tomorrow, ask for a link, or ask ${owner}.`
  );
}

export const TRIAL_FAILED_MESSAGE =
  "I couldn't start a trial just now — it's not you. Try again in a moment.";

export function outOfQuestionsTrialMessage(owner: string): string {
  return (
    "That's all the questions in this trial. " +
    `Ask for a link, or ask ${owner}, if there's more you'd like to know.`
  );
}

/** The button that starts a trial, where the composer would be. */
export const TRY_IT = "Try me! Ask a few questions";

/**
 * Said beside that button, because it is true of pressing it and someone
 * should know before they do. Accurate to the letter: the backend keeps only
 * an HMAC of the address under a key for that UTC day, and drops it when the
 * day ends (backend/app/services/trial/keys.py); and it sets a cookie holding
 * the trial's date, for TRIAL_COOKIE_DAYS (services/trial/cookie.py).
 */
export const TRIAL_NOTICE =
  "To keep this fair, a scrambled form of your IP address is kept until the " +
  "end of the day, and this browser remembers your trial for 30 days.";

/** A question over the length limit, refused before it cost anything. */
export function tooLongMessage(limit: number): string {
  return (
    `That one's a bit long for me — keep questions to ${limit} characters ` +
    `or fewer and ask again. It didn't cost you a question.`
  );
}

/**
 * Why the composer is shut.
 *
 * Short because they are placeholders, and a placeholder is laid out *inside* a
 * one-row textarea: anything that wraps makes the field two lines tall and
 * scrollable before a character has been typed. The long version of each is
 * already in the transcript, which is where there is room for it.
 *
 * Still two strings rather than one. Running out of questions and never having
 * had a session are both dead ends, but telling someone whose session is fine
 * that their link is broken is the wrong dead end.
 */
export const NO_QUESTIONS_LEFT = "No questions left";
export const NO_SESSION = "Link can't start a session";

/** The composer's prompt. Short for the same reason as the two above. */
export const COMPOSER_PLACEHOLDER = "Ask a question…";

/**
 * The greeting, once there is a name to use. Markdown, like every message: a
 * blank line is what starts the second paragraph — a single newline is read
 * as a space.
 */
export function hello(name: string, owner: string): string {
  return `Hi ${name}! 👋\n\nWhat would you like to know about ${owner}?`;
}

/**
 * Turned away by the rate limiter, with the wait if the response named one.
 *
 * Deliberately reassuring about the allowance: this is the refusal that does
 * *not* cost a question, and someone who has just been told "no" has no way to
 * know that unless it says so.
 */
export function rateLimitedMessage(
  retryAfter: number | null,
): string {
  const wait = retryAfter
    ? `about ${retryAfter} second${retryAfter === 1 ? "" : "s"}`
    : "a moment";

  return (
    `That came through a bit quickly, so it didn't go anywhere. ` +
    `Give it ${wait} and ask again — your questions are all still there.`
  );
}
