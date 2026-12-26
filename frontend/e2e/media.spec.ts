import { expect, type Page, type Request, type Route, test } from "@playwright/test";

import { mockBackend, openChat, replyWith, waitForReady } from "./backend";
import { type Open, SURFACES } from "./surfaces";

/** Pictures and videos in a reply (components/view/MediaView, MediaViewer). */

const PHONE = {
  id: "phone",
  kind: "image",
  url: "/media/phone.webp?v=1",
  poster_url: null,
  title: "On a phone",
  description: "A question answered with code",
  alt: "The chat on a phone",
  seconds: null,
  question: "How does the chat show code from GitHub?",
  record: "AI CV Chat Application",
};
/** Written with no question, so the viewer offers none. */
const PARTS = {
  ...PHONE,
  id: "parts",
  url: "/media/parts.webp?v=1",
  title: "How it fits together",
  alt: "Four boxes",
  question: null,
};
const DEMO = {
  ...PHONE,
  id: "demo",
  kind: "video",
  url: "/media/demo.mp4?v=1",
  poster_url: "/media/demo.webp?v=1",
  title: "Short demo",
  alt: "The chat in use",
  seconds: 84,
  question: "What happens between asking and the answer?",
};

/** A collection, as the backend lists one: its items' questions already filled. */
const SCREENS = {
  id: "screens",
  kind: "collection",
  title: "On every screen",
  description: "Where the chat runs",
  question: "How does it adapt to the screen?",
  record: "AI CV Chat Application",
  items: [
    { ...PHONE, id: "wide", url: "/media/wide.webp?v=1", title: "On a laptop", question: "How does it adapt to the screen?" },
    { ...PHONE, id: "tall", url: "/media/tall.webp?v=1", title: "Tall and narrow", question: "Why so narrow?" },
    { ...DEMO, id: "clip", url: "/media/clip.mp4?v=1", poster_url: "/media/clip.webp?v=1", title: "A clip", question: "How does it adapt to the screen?" },
  ],
};

const COLLECTION_REPLY = "Here:\n\n```media\nscreens\nparts\n```\n\nThat is all.";

/** Drawn, so the suite keeps no pictures. The page only cares that it is one. */
const PICTURE = `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="2400"><rect width="1200" height="2400" fill="#94b4c1"/></svg>`;

const REPLY = "Here it is:\n\n```media\nphone\nparts\nnot-a-real-id\ndemo\n```\n\nThat is all.";

for (const [surface, open] of Object.entries(SURFACES)) {
  test.describe(surface, () => {
    test("each item is described, and an unknown id is passed over", async ({ page }) => {
      await ask(page, open, REPLY);

      await expect(page.locator(".media-row")).toHaveCount(3);
      await expect(page.locator(".media-row").first()).toContainText("A question answered with code");
      await expect(page.locator(".media-length")).toHaveText("1:24");
      await expect(page.getByText("not-a-real-id")).toHaveCount(0);
    });

    test("its rows touch, with no list's bullet or gap", async ({ page }) => {
      await ask(page, open, REPLY);

      const second = page.locator(".media-list > li").nth(1);
      await expect(second).toHaveCSS("margin-top", "0px");
      await expect(second).toHaveCSS("list-style-type", "none");
    });

    test("one opens over the whole window, and fits it", async ({ page }) => {
      await ask(page, open, REPLY);
      await openItem(page, "On a phone");

      const viewer = await page.locator(".media-viewer").boundingBox();
      expect(viewer).toMatchObject({ x: 0, y: 0, ...page.viewportSize() });

      const picture = page.locator(".media-slide img").first();
      await expect.poll(() => picture.evaluate(heightOf)).toBeGreaterThan(100);
      expect(await picture.evaluate(spillPastParent)).toBeLessThanOrEqual(0);
    });

    test("it opens on the one pressed, and the arrows move through them", async ({ page }) => {
      await ask(page, open, REPLY);
      await openItem(page, "How it fits together");
      await expect(page.getByText("2 of 3")).toBeVisible();

      await page.getByRole("button", { name: "Previous" }).click();
      await expect(page.getByText("1 of 3")).toBeVisible();
      await expect(page.getByRole("button", { name: "Previous" })).toBeDisabled();

      await page.keyboard.press("ArrowRight");
      await expect(page.getByText("2 of 3")).toBeVisible();
      await expect(page.locator(".media-caption")).toContainText("How it fits together");
    });

    test("closing puts the focus back on the row", async ({ page }) => {
      await ask(page, open, REPLY);
      await openItem(page, "On a phone");

      await page.keyboard.press("Escape");
      await expect(page.locator(".media-viewer")).toHaveCount(0);
      await expect(page.locator(".media-row").first()).toBeFocused();
    });
  });
}

test("its own question is offered, and goes in the composer unsent", async ({ page }) => {
  await ask(page, openChat, REPLY);
  await openItem(page, "Short demo");
  await page.getByRole("button", { name: `Ask: ${DEMO.question}` }).click();

  await expect(page.locator(".media-viewer")).toHaveCount(0);
  await expect(page.getByLabel("Your question")).toHaveValue(DEMO.question);
});

test("one written with no question offers none", async ({ page }) => {
  await ask(page, openChat, REPLY);
  await openItem(page, "How it fits together");

  await expect(page.locator(".media-ask")).toHaveCount(0);
});

test("a question from here may be swapped for another's", async ({ page }) => {
  await ask(page, openChat, REPLY);
  await openItem(page, "Short demo");
  await page.locator(".media-ask").click();
  await openItem(page, "On a phone");
  await page.locator(".media-ask").click();

  await expect(page.getByLabel("Your question")).toHaveValue(PHONE.question);
});

test("a question half typed is not replaced", async ({ page }) => {
  await ask(page, openChat, REPLY);
  await page.getByLabel("Your question").fill("What about");
  await openItem(page, "On a phone");

  await expect(page.locator(".media-ask")).toHaveCount(0);
});

test("a video is fetched only when it is opened", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", notePath.bind(null, asked));

  await ask(page, openChat, REPLY);
  await expect.poll(() => asked.some(isStill)).toBe(true);
  expect(asked.some(isVideo)).toBe(false);

  await openItem(page, "Short demo");
  await expect.poll(() => asked.some(isVideo)).toBe(true);
});

test("a video stepped to loads its size, so its controls fit it", async ({ page }) => {
  await ask(page, openChat, REPLY);
  await openItem(page, "How it fits together");
  const video = page.locator(".media-slide video");
  await expect(video).toHaveAttribute("preload", "none");

  await page.getByRole("button", { name: "Next" }).click();
  await expect(video).toHaveAttribute("preload", "metadata");
});

test("Escape does not reach the host's page", async ({ page }) => {
  await ask(page, SURFACES.embedded!, REPLY);
  // A page function travels alone, so the listener goes as its own source.
  await page.evaluate(`document.addEventListener("keydown", ${markEscape})`);
  await openItem(page, "On a phone");

  await page.keyboard.press("Escape");
  await expect(page.locator(".media-viewer")).toHaveCount(0);
  await expect(page.locator("html")).not.toHaveAttribute("data-escaped");
});

test("the viewer is solid on a host that makes the chat's background transparent", async ({ page }) => {
  await ask(page, SURFACES.embedded!, REPLY);
  // As mringdal.com does, laying the chat on its own page.
  await page.addStyleTag({ content: "workchat-chat { --chat-bg: transparent; --chat-fade: rgb(27, 46, 66); }" });
  await openItem(page, "On a phone");

  await expect(page.locator(".media-viewer")).toHaveCSS("background-color", "rgb(27, 46, 66)");
});

test("a reply with only unknown ids shows its words and no frame", async ({ page }) => {
  await ask(page, openChat, "Words.\n\n```media\nnope\n```\n\nMore words.");
  await expect(page.locator(".view")).toHaveCount(0);
});

test("a list that will not load leaves the words", async ({ page }) => {
  await page.route("**/media", refuse);
  await ask(page, openChat, REPLY, { media: false });
  await expect(page.locator(".view")).toHaveCount(0);
});

test("an image from an address in the reply is a link, and is not fetched", async ({ page }) => {
  const asked: string[] = [];
  page.on("request", noteUrl.bind(null, asked));

  await ask(page, openChat, "![A chart](https://elsewhere.example/x.png)\n\nMore words. That is all.");
  await expect(page.getByRole("link", { name: "A chart" })).toHaveAttribute("href", "https://elsewhere.example/x.png");
  expect(asked.filter(isElsewhere)).toEqual([]);
});

for (const [surface, open] of Object.entries(SURFACES)) {
  test(`${surface}: a collection is one row, saying what it holds`, async ({ page }) => {
    await ask(page, open, COLLECTION_REPLY);

    await expect(page.locator(".media-row")).toHaveCount(2);
    const row = page.locator(".media-row", { hasText: "On every screen" });
    await expect(row).toContainText("2 pictures · 1 video");
    await expect(row.locator(".media-stack img")).toHaveCount(3);
  });
}

test("a collection opens on its first item, with the rest of the reply after it", async ({ page }) => {
  await ask(page, openChat, COLLECTION_REPLY);
  await openItem(page, "On every screen");

  await expect(page.getByText("1 of 4")).toBeVisible();
  await expect(page.locator(".media-caption")).toContainText("On a laptop");

  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".media-caption")).toContainText("Tall and narrow");
});

test("the row after a collection opens past its items", async ({ page }) => {
  await ask(page, openChat, COLLECTION_REPLY);
  await openItem(page, "How it fits together");

  await expect(page.getByText("4 of 4")).toBeVisible();
});

test("an item offers the collection's question, unless it has its own", async ({ page }) => {
  await ask(page, openChat, COLLECTION_REPLY);
  await openItem(page, "On every screen");
  await expect(page.locator(".media-ask")).toContainText("How does it adapt to the screen?");

  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".media-ask")).toContainText("Why so narrow?");
});

test("an item in a collection can be shown alone", async ({ page }) => {
  await ask(page, openChat, "Here:\n\n```media\ntall\n```\n\nThat is all.");

  await expect(page.locator(".media-row")).toHaveCount(1);
  await expect(page.locator(".media-row")).toContainText("Tall and narrow");
  await expect(page.locator(".media-stack")).toHaveCount(0);
});

test("a collection named with one of its items shows that item once", async ({ page }) => {
  await ask(page, openChat, "Here:\n\n```media\nscreens\ntall\n```\n\nThat is all.");
  await openItem(page, "On every screen");

  await expect(page.getByText("1 of 3")).toBeVisible();
});

/** Asks a question on the given surface and waits for the reply to be whole. */
async function ask(page: Page, open: Open, reply: string, { media = true } = {}) {
  await mockBackend(page, { stream: replyWith(reply) });
  if (media) {
    await page.route("**/media", serveList);
    await page.route("**/media/*", serveFile);
  }
  await open(page);
  await waitForReady(page);
  await page.getByLabel("Your question").fill("What does it look like?");
  await page.getByLabel("Your question").press("Enter");
  await expect(page.getByText(/That is all\.|More words\./)).toBeVisible();
}

async function openItem(page: Page, title: string) {
  await page.locator(".media-row", { hasText: title }).click();
  await expect(page.locator(".media-viewer")).toBeVisible();
}

/** Open to any origin, as the embed's page is not the API's. */
function serveList(route: Route) {
  return route.fulfill({
    headers: { "Access-Control-Allow-Origin": "*" },
    json: [PHONE, PARTS, DEMO, SCREENS],
  });
}

function serveFile(route: Route) {
  return isVideo(route.request().url())
    ? route.fulfill({ status: 404 })
    : route.fulfill({ contentType: "image/svg+xml", body: PICTURE });
}

function refuse(route: Route) {
  return route.abort();
}

function notePath(asked: string[], request: Request) {
  asked.push(new URL(request.url()).pathname);
}

function noteUrl(asked: string[], request: Request) {
  asked.push(request.url());
}

function isElsewhere(url: string): boolean {
  return url.includes("elsewhere");
}

function isVideo(url: string): boolean {
  return url.includes(".mp4");
}

function isStill(url: string): boolean {
  return url.endsWith("/media/demo.webp");
}

/* Run in the page, so each stands alone. */

function heightOf(element: Element) {
  return element.clientHeight;
}

function spillPastParent(element: Element) {
  const box = element.getBoundingClientRect();
  const parent = element.parentElement!.getBoundingClientRect();
  return Math.max(box.height - parent.height, box.width - parent.width);
}

/* Listens on the host's document, as a host closing its own dialog would. */
function markEscape(event: KeyboardEvent) {
  if (event.key === "Escape") {
    document.documentElement.dataset.escaped = "yes";
  }
}
