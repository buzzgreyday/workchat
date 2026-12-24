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

function heightOf(element: Element) {
  return element.clientHeight;
}

function readClipboard() {
  return navigator.clipboard.readText();
}

function removeClipboard() {
  Object.defineProperty(navigator, "clipboard", { value: undefined });
}
