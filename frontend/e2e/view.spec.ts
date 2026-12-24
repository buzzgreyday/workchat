import { readFileSync } from "node:fs";

import { expect, type Page, type Route, test } from "@playwright/test";

import { mockBackend, openChat, replyWith, waitForReady } from "./backend";

/**
 * Code and tables in a reply (components/view).
 *
 * The first four tests run twice: on the page itself and in the element on
 * somebody else's page, because the two get their styles by different roads —
 * a stylesheet, and a sheet rewritten for a shadow root — and nothing else in
 * this suite would notice the second one missing.
 */
const LONG_LINE =
  'raise ValueError(f"CV_MODE must be one of {modes}, and it is checked at startup so it cannot be missed; got {raw!r}")';

const CODE = [
  "async def scan(path: Path) -> list[Record]:",
  "    # <b>Not markup</b>, whatever it looks like",
  `    ${LONG_LINE}`,
].join("\n");

const REPLY = `Here it is, from \`scan\`:

\`\`\`python backend/app/services/indexing.py
${CODE}
\`\`\`

| Language | Repositories | Share |
| --- | --- | ---: |
| Python | A fairly long list of repositories here | 61% |
| TypeScript | A shorter list | 24% |
`;

/** A narrow page of somebody else's, with this build's element on it. */
const HOST_PAGE = `<!doctype html><meta name="viewport" content="width=device-width">
  <style>body{margin:0;font-family:serif;background:#fff}</style>
  <div style="height:600px;max-width:380px">
    <workchat-chat claim="a-claim-token" api-url="/api"></workchat-chat>
  </div><script type="module" src="/embed.js"></script>`;

/**
 * A light page that hands the chat a light palette, as EMBED.md allows. Code
 * takes its colours from these, so it has to stay readable on white too.
 */
const LIGHT_HOST_PAGE = `<!doctype html><meta name="viewport" content="width=device-width">
  <style>
    body{margin:0;background:#fff}
    workchat-chat{--chat-bg:#fff;--chat-panel:#fff;--chat-panel-alt:#f4f4f5;
      --chat-border:#d4d4d8;--chat-text:#18181b;--chat-text-muted:#52525b;
      --chat-accent:#1a56db;--chat-on-accent:#fff}
  </style>
  <div style="height:600px;max-width:380px">
    <workchat-chat claim="a-claim-token" api-url="/api"></workchat-chat>
  </div><script type="module" src="/embed.js"></script>`;

/** WCAG's AA for body text: code is read, not glanced at. */
const READABLE_CONTRAST = 4.5;

type Open = (page: Page) => Promise<void>;

const SURFACES: Record<string, Open> = {
  standalone: openChat,
  embedded: openEmbedded,
};

for (const [surface, open] of Object.entries(SURFACES)) {
  test.describe(surface, () => {
    test("a long line scrolls in its frame and widens nothing", async ({ page }) => {
      await ask(page, open, REPLY);

      const widths = await page.locator(".chat-log").evaluate(measureLog);
      expect(widths.spill).toBeLessThanOrEqual(0);
      expect(widths.bubble).toBeLessThanOrEqual(widths.log);

      // Styled at all, which a sheet that never reached the shadow root is not.
      await expect(page.locator(".view-body").first()).toHaveCSS("overflow-x", "auto");
    });

    test("wrapping puts a long line on the screen", async ({ page }) => {
      await ask(page, open, REPLY);

      await page.getByRole("button", { name: "Wrap long lines" }).click();
      await expect(page.locator(".view-code").first()).toHaveAttribute("data-wrapped");
      expect(await page.locator(".view-body").first().evaluate(sidewaysSpill)).toBeLessThanOrEqual(0);
    });

    test("code is coloured, named, and never read as markup", async ({ page }) => {
      await ask(page, open, REPLY);

      await expect(page.locator(".view-path").first()).toHaveText("backend/app/services/indexing.py");
      await expect(page.locator(".view-code b")).toHaveCount(0);

      // However little room there is, the folders give way before the file.
      expect(await page.locator(".view-file").first().evaluate(sidewaysSpill)).toBeLessThanOrEqual(0);

      const colours = new Set([
        await colourOf(page, ".hljs-keyword"),
        await colourOf(page, ".hljs-string"),
        await colourOf(page, ".hljs-comment"),
      ]);
      expect(colours.size).toBe(3);
    });

    test("a table is framed too", async ({ page }) => {
      await ask(page, open, REPLY);
      await expect(page.locator(".view .view-table td").first()).toHaveText("Python");
    });
  });
}

/** Where code's colours come from: the chat's own dark palette, and a host's light one. */
const PALETTES: Record<string, Open> = {
  "the chat's own palette": openChat,
  "a light host's palette": openLightHost,
};

for (const [palette, open] of Object.entries(PALETTES)) {
  test(`strings and values are readable on ${palette}`, async ({ page }) => {
    await ask(page, open, "```python\nlimit = 25\nname = \"cv\"\n```");

    const background = await page.locator(".view").first().evaluate(luminanceOf, "backgroundColor" as const);
    for (const selector of [".hljs-string", ".hljs-number"]) {
      const text = await page.locator(selector).first().evaluate(luminanceOf, "color" as const);
      expect(contrast(text, background), selector).toBeGreaterThanOrEqual(READABLE_CONTRAST);
    }
  });
}

test("copy takes the code exactly, and says so", async ({ page, context, browserName }) => {
  // Reading the clipboard back needs a permission that only Chromium lets a
  // test grant. The refusal below runs everywhere.
  test.skip(browserName !== "chromium", "only Chromium lets a test grant clipboard-read");
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await ask(page, openChat, REPLY);

  await page.getByRole("button", { name: "Copy code" }).click();
  await expect(page.getByText("Copied", { exact: true })).toBeAttached();
  expect(await page.evaluate(readClipboard)).toBe(CODE);
});

test("copy that is refused says so", async ({ page }) => {
  await page.addInitScript(removeClipboard);
  await ask(page, openChat, REPLY);

  await page.getByRole("button", { name: "Copy code" }).click();
  await expect(page.getByText("Couldn't copy")).toBeAttached();
});

test("long code is folded, and unfolds", async ({ page }) => {
  await ask(page, openChat, `\`\`\`python\n${numberedLines(60)}\n\`\`\``);
  const code = page.locator(".view-code");

  const folded = await code.evaluate(heightOf);
  await page.getByRole("button", { name: "Show all 60 lines" }).click();
  expect(await code.evaluate(heightOf)).toBeGreaterThan(folded * 2);
  await expect(page.getByRole("button", { name: "Show fewer lines" })).toBeVisible();
});

test("a language it does not know is shown plain", async ({ page }) => {
  await ask(page, openChat, "```brainfuck\n+++.\n```");
  await expect(page.locator(".view-code")).toHaveText("+++.");
  await expect(page.locator(".view-title")).toHaveText("brainfuck");
});

/** Asks a question on the given surface and waits for the reply's first view. */
async function ask(page: Page, open: Open, reply: string) {
  await mockBackend(page, { stream: replyWith(reply) });
  await open(page);
  await waitForReady(page);
  await page.getByLabel("Your question").fill("Show me the code");
  await page.getByLabel("Your question").press("Enter");
  await expect(page.locator(".view").first()).toBeVisible();
}

/** Both files from here: the point is this build's element. */
async function openEmbedded(page: Page) {
  await page.route("**/host-page", serveHostPage);
  await page.route("**/embed.js", serveEmbed);
  await page.goto("/host-page");
}

async function openLightHost(page: Page) {
  await page.route("**/light-host-page", serveLightHostPage);
  await page.route("**/embed.js", serveEmbed);
  await page.goto("/light-host-page");
}

function serveLightHostPage(route: Route) {
  return route.fulfill({ contentType: "text/html", body: LIGHT_HOST_PAGE });
}

function serveHostPage(route: Route) {
  return route.fulfill({ contentType: "text/html", body: HOST_PAGE });
}

function serveEmbed(route: Route) {
  return route.fulfill({
    contentType: "text/javascript",
    body: readFileSync("public/embed.js", "utf8"),
  });
}

function colourOf(page: Page, selector: string) {
  return page.locator(selector).first().evaluate(textColour);
}

/** WCAG's contrast ratio between two relative luminances. */
function contrast(first: number, second: number): number {
  const [lighter, darker] = first > second ? [first, second] : [second, first];

  return (lighter + 0.05) / (darker + 0.05);
}

function numberedLines(count: number): string {
  return Array.from({ length: count }, assignment).join("\n");
}

function assignment(_: unknown, index: number): string {
  return `x${index} = ${index}`;
}

/*
 * The functions below run in the page, passed to `evaluate`, so each must
 * stand alone: Playwright sends its source, not its scope.
 */

function measureLog(log: Element) {
  return {
    spill: log.scrollWidth - log.clientWidth,
    bubble: log.querySelector(".message-bot:last-of-type .message-bubble")!.getBoundingClientRect().right,
    log: log.getBoundingClientRect().right,
  };
}

/** How far an element's content runs past its box, sideways. */
function sidewaysSpill(element: Element) {
  return element.scrollWidth - element.clientWidth;
}

function textColour(element: Element) {
  return getComputedStyle(element).color;
}

/**
 * A colour of an element, `color` or `backgroundColor`, as WCAG's relative
 * luminance. Through a canvas, so any colour syntax the browser computes,
 * oklch included, comes out as sRGB.
 */
function luminanceOf(element: Element, property: "color" | "backgroundColor") {
  const context = document.createElement("canvas").getContext("2d")!;
  context.fillStyle = getComputedStyle(element)[property];
  context.fillRect(0, 0, 1, 1);
  const pixel = context.getImageData(0, 0, 1, 1).data;
  const weights = [0.2126, 0.7152, 0.0722];
  let luminance = 0;
  for (let channel = 0; channel < 3; channel++) {
    const value = pixel[channel]! / 255;
    const linear = value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    luminance += weights[channel]! * linear;
  }
  return luminance;
}

function heightOf(element: Element) {
  return element.clientHeight;
}

function readClipboard() {
  return navigator.clipboard.readText();
}

function removeClipboard() {
  Object.defineProperty(navigator, "clipboard", { value: undefined });
}
