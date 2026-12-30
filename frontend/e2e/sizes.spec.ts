import { expect, type Page, test } from "@playwright/test";

import { mockBackend, openChat, replyWith, waitForReady } from "./backend";

/** What makes the conversation easy to read: line length, spacing, a clear foot. */

const LONG_ANSWER = "He rebuilt a document flow that sometimes lost shipments. ".repeat(12);

test.beforeEach(async ({ page }) => {
  await mockBackend(page, { stream: replyWith(LONG_ANSWER) });
  await openChat(page);
  await waitForReady(page);
  await ask(page, "First?");
  await ask(page, "Second?");
});

test("an answer is as wide as there is room for, up to 38rem", async ({ page }) => {
  const answer = await boxOf(page, ".message-bot .message-bubble", 1);
  const row = await boxOf(page, ".message-bot", 1);

  expect(answer.width).toBeCloseTo(Math.min(row.width, 38 * 16), 0);
});

test("a question is closer to its answer than to the one before", async ({ page }) => {
  const firstAnswer = await boxOf(page, ".message-bot .message-bubble", 1);
  const question = await boxOf(page, ".message-user .message-bubble", 1);
  const itsAnswer = await boxOf(page, ".message-bot .message-bubble", 2);

  expect(question.y - bottomOf(firstAnswer)).toBeCloseTo(24, 0);
  expect(itsAnswer.y - bottomOf(question)).toBeCloseTo(12, 0);
});

test("nothing of the conversation shows below the box to type in", async ({ page }) => {
  await scrollTo(page, "end");
  const clip = await stripBelowTheBox(page);
  const withNothingBehind = await page.screenshot({ clip });

  await scrollTo(page, "middle");
  const withAnAnswerBehind = await page.screenshot({ clip });

  expect(withAnAnswerBehind.equals(withNothingBehind)).toBe(true);
});

async function ask(page: Page, question: string) {
  await page.getByLabel("Your question").fill(question);
  await page.getByLabel("Your question").press("Enter");
  await expect(page.locator(".message-user").last()).toHaveText(question);
  await waitForReady(page);
}

type Box = { x: number; y: number; width: number; height: number };

async function boxOf(page: Page, selector: string, place: number): Promise<Box> {
  return (await page.locator(selector).nth(place).boundingBox())!;
}

function bottomOf(box: Box) {
  return box.y + box.height;
}

async function scrollTo(page: Page, place: "middle" | "end") {
  await page.locator(".chat-log").evaluate((log, share) => {
    log.scrollTo({ top: log.scrollHeight * share, behavior: "instant" });
  }, place === "end" ? 1 : 0.25);
}

/** Between the box and the foot of what scrolls, as far as the send button's glow. */
async function stripBelowTheBox(page: Page): Promise<Box> {
  const box = await boxOf(page, ".composer-box", 0);
  const dock = await boxOf(page, ".chat-dock", 0);
  const top = Math.ceil(bottomOf(box)) + 1;

  return { x: box.x + 2, y: top, width: box.width * 0.8, height: Math.round(bottomOf(dock)) - top };
}
