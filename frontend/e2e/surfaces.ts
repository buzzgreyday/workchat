import { readFileSync } from "node:fs";

import type { Page, Route } from "@playwright/test";

import { openChat } from "./backend";

/**
 * The two places the chat is delivered to: its own page, and the element on
 * somebody else's. They get their styles by different roads — a stylesheet,
 * and a sheet rewritten for a shadow root — so what a reply shows is tested
 * on both.
 */

/** A narrow page of somebody else's, with this build's element on it. */
const HOST_PAGE = `<!doctype html><meta name="viewport" content="width=device-width">
  <style>body{margin:0;font-family:serif;background:#fff}</style>
  <div style="height:600px;max-width:380px">
    <workchat-chat claim="a-claim-token" api-url="/api" owner-name="Ada Lovelace" owner-pronouns="she"></workchat-chat>
  </div><script type="module" src="/embed.js"></script>`;

export type Open = (page: Page) => Promise<void>;

export const SURFACES: Record<string, Open> = {
  standalone: openChat,
  embedded: openEmbedded,
};

/** Both files from here: the point is this build's element. */
export async function openEmbedded(page: Page) {
  await page.route("**/host-page", serveHostPage);
  await page.route("**/embed.js", serveEmbed);
  await page.goto("/host-page");
}

function serveHostPage(route: Route) {
  return route.fulfill({ contentType: "text/html", body: HOST_PAGE });
}

export function serveEmbed(route: Route) {
  return route.fulfill({
    contentType: "text/javascript",
    body: readFileSync("public/embed.js", "utf8"),
  });
}
