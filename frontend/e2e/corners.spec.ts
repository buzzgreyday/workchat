import { expect, type Page, test } from "@playwright/test";

import { mockBackend, openChat, waitForReady } from "./backend";
import { openEmbedded } from "./surfaces";

/** The shape of the corners: one variable, `--chat-corner-shape`. */

const SHAPED = [".message-bubble", ".composer-box", ".composer-field", ".button-send", ".button-starter"];

test("this site's corners are squircles, and its pills are left round", async ({ page }) => {
  await mockBackend(page);
  await openChat(page);
  await waitForReady(page);

  expect(await shapesOf(page, SHAPED)).toEqual(SHAPED.map(() => "squircle"));
  expect(await shapesOf(page, [".usage-badge", ".chat-jump"])).toEqual(["round", "round"]);
});

test("a host's are round until it says otherwise", async ({ page }) => {
  await mockBackend(page);
  await openEmbedded(page);
  await waitForReady(page);
  const all = [".chat-frame-card", ...SHAPED];

  expect(await shapesOf(page, all)).toEqual(all.map(() => "round"));
  await expect(page.locator(".composer-field")).toHaveCSS("border-top-left-radius", "14px");

  await page.addStyleTag({
    content: "workchat-chat { --chat-corner-shape: squircle; --chat-radius: 20px; }",
  });
  // Polled: a button eases into a new shape.
  await expect.poll(() => shapesOf(page, all)).toEqual(all.map(() => "squircle"));
  await expect(page.locator(".composer-field")).toHaveCSS("border-top-left-radius", "28px");
});

function shapesOf(page: Page, selectors: string[]) {
  return Promise.all(selectors.map((selector) => page.locator(selector).first().evaluate(shapeOf)));
}

/** Runs in the page. A browser may answer with the curve a keyword stands for. */
function shapeOf(element: Element) {
  const shape = getComputedStyle(element).getPropertyValue("corner-top-left-shape");
  return { "superellipse(2)": "squircle", "superellipse(1)": "round" }[shape] ?? shape;
}
