import { expect, type Page, test } from "@playwright/test";

import { gate, mockBackend, openChat, replyWith, waitForReady } from "./backend";
import { openEmbedded, SURFACES } from "./surfaces";

/** The questions offered under the greeting (components/chat/Starters). */

/** Named after the owner both surfaces are set up with, not the default one. */
const FIRST = "What problem has Ada Lovelace solved that shows her way of working?";

for (const [surface, open] of Object.entries(SURFACES)) {
  test.describe(surface, () => {
    test("a press asks the question, and they are gone", async ({ page }) => {
      await mockBackend(page, { stream: replyWith("He rebuilt a flow.") });
      await open(page);
      await waitForReady(page);
      await expect(starters(page)).toHaveCount(3);

      await page.getByRole("button", { name: FIRST }).click();

      await expect(page.locator(".message-user")).toHaveText(FIRST);
      await expect(page.getByText("He rebuilt a flow.")).toBeVisible();
      await expect(starters(page)).toHaveCount(0);
    });

    test("they are the send button in another colour, whatever the theme", async ({ page }) => {
      await mockBackend(page);
      await open(page);
      await waitForReady(page);
      await expectOwnColour(page);

      await page.addStyleTag({
        content: `:root, workchat-chat {
          --chat-starter-bg: rgb(120, 40, 90) !important;
          --chat-starter-text: rgb(255, 240, 250) !important;
        }`,
      });

      await expect(starters(page).first()).toHaveCSS("background-color", "rgb(120, 40, 90)");
      await expect(starters(page).first()).toHaveCSS("color", "rgb(255, 240, 250)");
      await expectOwnColour(page);
    });

    test("all three fit the width, and are big enough for a finger", async ({ page }) => {
      await mockBackend(page);
      await open(page);
      await waitForReady(page);

      expect(await page.locator(".chat-log").evaluate(sidewaysSpill)).toBeLessThanOrEqual(0);
      for (const starter of await starters(page).all()) {
        expect((await starter.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      }
    });
  });
}

test("they are as wide as a long answer", async ({ page }) => {
  await mockBackend(page, { stream: replyWith("A long answer. ".repeat(30)) });
  await openChat(page);
  await waitForReady(page);
  const starter = (await starters(page).first().boundingBox())!;

  await starters(page).first().click();
  await waitForReady(page);

  const answer = (await page.locator(".message-bot .message-bubble").last().boundingBox())!;
  expect(starter.x).toBeCloseTo(answer.x, 0);
  expect(starter.width).toBeCloseTo(answer.width, 0);
});

test("a question being typed puts them away, and clearing it brings them back", async ({ page }) => {
  await mockBackend(page);
  await openChat(page);
  await waitForReady(page);

  await page.getByLabel("Your question").fill("Does he");
  await expect(starters(page)).toHaveCount(0);

  await page.getByLabel("Your question").fill("");
  await expect(starters(page)).toHaveCount(3);
});

test("they wait for the greeting", async ({ page }) => {
  const { held, release } = gate();
  await mockBackend(page, { holdClaim: held });
  await openChat(page);

  await expect(page.getByLabel("Generating a reply")).toBeVisible();
  await expect(starters(page)).toHaveCount(0);

  release();
  await expect(starters(page)).toHaveCount(3);
});

test("none are offered when there is nothing to ask with", async ({ page }) => {
  await mockBackend(page, { remaining: 0 });
  await openChat(page);
  await expect(page.getByText(/Hi Ada/)).toBeVisible();
  await expect(page.getByLabel("Your question")).toBeDisabled();
  await expect(starters(page)).toHaveCount(0);
});

test("none are offered on a link already used", async ({ page }) => {
  await mockBackend(page, { claim: "spent" });
  await openChat(page);
  await expect(page.getByText(/already been used/)).toBeVisible();
  await expect(starters(page)).toHaveCount(0);
});

test("a name without pronouns is a they", async ({ page }) => {
  await mockBackend(page);
  await openEmbedded(page);
  await waitForReady(page);

  await page.locator("workchat-chat").evaluate((chat) => chat.removeAttribute("owner-pronouns"));

  await expect(starters(page).first()).toHaveText(FIRST.replace(" her ", " their "));
});

test("they work from a keyboard", async ({ page }) => {
  await mockBackend(page, { stream: replyWith("An answer.") });
  await openChat(page);
  await waitForReady(page);

  await page.getByRole("button", { name: FIRST }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".message-user")).toHaveText(FIRST);
});

for (const [surface, open] of Object.entries(SURFACES)) {
  test(`${surface}: a keyboard goes on from the conversation after one`, async ({ page }) => {
    await mockBackend(page, { stream: replyWith("An answer.") });
    await open(page);
    await waitForReady(page);
    // Where a Tab would land if the place were lost with the button.
    await page.evaluate(addLinkAtTheTop);

    await page.getByRole("button", { name: FIRST }).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByText("An answer.")).toBeVisible();
    await waitForReady(page);

    // The browser keeps the place itself, so nothing here moves the focus. Next
    // is the box to type in, or the button to the end where that shows.
    await page.keyboard.press("Tab");
    await expect(page.locator(".chat-dock :focus")).toHaveCount(1);
  });
}

test("they do not come back with a conversation after a reload", async ({ page }) => {
  await mockBackend(page, { stream: replyWith("An answer.") });
  await openChat(page);
  await waitForReady(page);
  await page.getByRole("button", { name: FIRST }).click();
  await expect(page.getByText("An answer.")).toBeVisible();

  await page.reload();
  await expect(page.getByText("An answer.")).toBeVisible();
  await expect(starters(page)).toHaveCount(0);
});

/** The ones that show: they are always on the page, and CSS says when. */
function starters(page: Page) {
  return page.locator(".button-starter:visible");
}

/**
 * Shaded like Send, and from its own colour: worked out once for the page, the
 * gradient and the glow came out in the send button's on every button.
 */
async function expectOwnColour(page: Page) {
  const starter = await starters(page).first().evaluate(readShading);
  const send = await page.locator(".button-send").evaluate(readShading);

  expect(starter.gradient).toContain("linear-gradient");
  expect(starter.layers).toBe(send.layers);
  expect(starter.colour).not.toBe(send.colour);
  expect(starter.gradient).not.toBe(send.gradient);
  expect(starter.shadow).not.toBe(send.shadow);
}

/* Run in the page, so each stands alone. */

function addLinkAtTheTop() {
  const link = document.createElement("a");
  link.href = "#top";
  link.textContent = "Top";
  document.body.prepend(link);
}

function readShading(element: Element) {
  const style = getComputedStyle(element);
  return {
    colour: style.backgroundColor,
    gradient: style.backgroundImage,
    shadow: style.boxShadow,
    layers: style.boxShadow.split("px,").length,
  };
}

function sidewaysSpill(element: Element) {
  return element.scrollWidth - element.clientWidth;
}
