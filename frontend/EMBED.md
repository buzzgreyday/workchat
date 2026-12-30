# Embedding workchat

The chat is published as a custom element from this deployment. A page adds a
script tag and an element; there is no package to install and no version to
pin, so a release here reaches every embedding page on its next load.

```html
<script type="module" src="https://chat.mringdal.com/embed.js"></script>

<workchat-chat
  api-url="https://api.mringdal.com"
  style="height: 100%"
></workchat-chat>
```

## The API

Versioned like an API, because it is one — and unlike a package, nobody can
stay behind on an old version. Adding an attribute, an event, a state, a
part or a variable is safe. Renaming or removing one breaks every page that embeds this.

**Attributes**

| Attribute | Meaning |
| --- | --- |
| `api-url` | Where the backend is. Defaults to `/api`. |
| `about` | Opens the composer with this question in it, unsent. |
| `claim` | A claim token, when the visitor followed a link. |
| `owner-name` | Whose CV this is. Defaults to the name in `lib/owner-defaults.ts`. |
| `owner-pronouns` | `he`, `she` or `they`, for the questions offered under the greeting. Left out, or anything else: `they` beside an `owner-name`, and the default owner's without one. |
| `header` | `none` hides the chat's header — its title and the questions-left badge. Anything else, or nothing, shows it. |
| `scrollbar` | `none` hides the conversation's scrollbar, in every browser, old WebKit included. It still scrolls, by wheel, touch and keys. Anything else, or nothing, shows its thin one. |
| `frame` | `page` drops the card — its border, corners, shadow and height cap — for a host that gives the chat a band of its own. Anything else, or nothing, keeps the card. |

The app reads the owner from the environment during its server render. An
embed has no server render, so the host page says who this is — or says
nothing and gets the default.

`owner-github` and `owner-linkedin` are gone. The links moved out of the chat
onto the standalone page, below the card, because an embedding page already
has its own way of pointing at its owner. Setting them does nothing now, and
breaks nothing: an attribute the element does not read is ignored.

`about` seeds the composer rather than asking: the visitor reads it, edits it
or deletes it, and a handful of questions is too few to spend one on wording
nobody saw. It is read on the element's first render, so set it in the markup
or before the element is inserted — React does the latter by itself. Changing
it later does not re-seed, which is what stops it overwriting what somebody is
halfway through typing.

`header="none"` is for a host that frames the chat with a header of its own,
such as a dialog with a title and a close button. The allowance the badge
would have shown still arrives, as `workchat-usage`; show it wherever the
host's header has room.

**Events** (bubbling and composed, so listen on the element)

| Event | Detail |
| --- | --- |
| `workchat-usage` | `{ used, remaining, max }` |

There is no close event. Running in the host's document, Escape reaches their
`<dialog>` on its own — forwarding it was something only a frame needed.

**States** (custom states, so select them in CSS)

| State | Meaning |
| --- | --- |
| `working` | The chat is busy, and showing it with its typing dots: while it opens its session, and from the moment a question is sent until its reply has finished, or broken off. |

```css
workchat-chat:state(working) {
  /* the chat at work */
}
```

It follows the typing dots, not only replies, so a host's look for "working"
appears whenever the chat itself looks busy: the moment after it loads, while
its session opens, as well as while it answers. A state rather than an event,
because what a host does with "the chat is at work" is a look, and a look belongs in the host's CSS: it can select the state
without a line of script, and the state is there when the stylesheet is, with
nothing to miss by listening too late. `:has()` reaches it from anywhere on the
page, so a host can light up something outside the chat while it works —
`body:has(workchat-chat:state(working)) .glow`. A browser without custom states
(before 2024) shows no state, and the chat works as it always has.

**Parts** (shadow parts, so style them with `::part()`)

| Part | What it is |
| --- | --- |
| `composer` | The box the question is typed in: exactly the size of the field, its corners the field's, positioned, so anything drawn in it with `::before` or `::after` sits on the field. The send button is inside it, at its end. |
| `transcript` | The conversation: the box that scrolls, with the box to type in held at its foot, its padding the margin round both. |
| `bubble` | Every message, a question or a reply. |
| `user-bubble`, `bot-bubble` | A question and a reply, each also a `bubble`. |
| `send` | The send button, inside the box at its end, centred in a one-line field's height. Its colours are `--chat-send-bg` and `--chat-send-icon`; the part is for its shape. |
| `starter` | Each question offered under the greeting, until the first is asked. They use `owner-name` and `owner-pronouns`. A button like the send button, in `--chat-starter-bg` and `--chat-starter-text`; the part is for its shape. |
| `jump` | The button to the end of the conversation, shown while there is more below than fits: round, in the raised surface, centred over the conversation's foot. |

```css
workchat-chat::part(composer)::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: inherit;
  /* a ring, a glow — whatever the host draws round the field */
}
```

For what a colour cannot do. The `--chat-*` variables each carry one value,
and the field's border is one colour; a host that wants something drawn round
the field — two colours moving across each other, a light running round it —
needs to reach the field itself, and a shadow root lets nothing in but its
parts. The box rather than the field: a textarea takes no `::before` or
`::after`, and the box is the same size, so whatever is drawn on it is drawn
on the field.

The others are for what a colour cannot change: a reply set as plain text,
with no bubble at all — no padding, no border, no shadow; a question raised
like a card, with a hairline and a light along its top; the margin round the
conversation, and its scrollbar; a round send button. Each part is a promise about the markup
under it, so there are only the ones a host has asked for, not one per piece
of the chat.

A part is the box, not its insides: its size, place and corners are the
promise, and what it holds may change. Style the box, and leave what is in it
— the field and the count, a reply's text and its links — to the `--chat-*`
variables. `::part()` reaches the box itself and its `::before` and
`::after`, and no further: not a scrollbar's own pseudo-elements, so a host
hides one with `scrollbar-width: none` rather than styling it. A host that styles the part
together with a state — `workchat-chat:state(working)::part(composer)` — draws
what the chat is doing round the place the visitor is looking.

**CSS variables** — the palette is the `--chat-*` set declared at the top of
`src/app/globals.css`: `--chat-bg`, `--chat-panel`, `--chat-border`, and the
rest. Its values are plain defaults, not the standalone site's look, which
lives in `src/app/theme.css` and never reaches an embed. Set them on the
element itself:

```css
workchat-chat {
  --chat-bg: #0b1020;
  --chat-accent: #7c5cff;
}
```

A rule the host page writes for the element outranks the element's own
`:host` defaults, so this needs nothing passed and no protocol to maintain.
Set them on an ancestor instead and the defaults inside win, because custom
properties inherit but are then overridden by the shadow tree's own
declaration — the element is the place to put them.

**Colours by part** — the palette is the quick way; these are the precise one.
Each defaults to the palette colour it has always used, so setting
`--chat-accent` still moves everything that follows the accent, and setting
one of these moves that part alone:

| Variable | Part | Default |
| --- | --- | --- |
| `--chat-title-color` | The header title | `--chat-text` |
| `--chat-user-bubble-bg`, `--chat-user-bubble-text` | The visitor's questions | `--chat-accent`, `--chat-on-accent` |
| `--chat-bot-bubble-bg`, `--chat-bot-bubble-text`, `--chat-bot-bubble-border` | The replies | `--chat-panel-alt`, `--chat-text`, `--chat-border` |
| `--chat-link` | Links in a reply | `--chat-accent` |
| `--chat-code-bg`, `--chat-code-text` | Code and tables in a reply | `--chat-bg`, `--chat-text` |
| `--chat-code-comment` | Comments in code; also its folders, buttons and table headings | `--chat-text-muted` |
| `--chat-code-keyword` | Keywords and types in code | `--chat-link` |
| `--chat-code-string`, `--chat-code-value` | Strings; numbers and constants | `--chat-link`, its hue turned either way |
| `--chat-typing` | The dots while a reply is written | `--chat-text-muted` |
| `--chat-scrollbar` | The transcript's scrollbar: a thin thumb, with no track and no arrows | `--chat-text-muted` |
| `--chat-fade` | What the conversation fades into as it scrolls behind the box to type in: the colour round the box | `--chat-panel` |
| `--chat-viewer-bg` | Behind a picture or video opened full screen. Never transparent: the conversation would show through | `--chat-fade` |
| `--chat-input-bg`, `--chat-input-text`, `--chat-input-placeholder`, `--chat-input-border` | The input | `--chat-panel-alt`, `--chat-text`, `--chat-text-muted`, `--chat-border` |
| `--chat-input-focus` | The input's border and glow on focus | `--chat-accent` |
| `--chat-send-bg`, `--chat-send-icon` | The send button | `--chat-accent`, `--chat-on-accent` |
| `--chat-starter-bg`, `--chat-starter-text` | The questions offered under the greeting | `--chat-accent` at 28% into `--chat-panel-alt`, `--chat-text` |
| `--chat-radius` | The base of every corner; buttons, bubbles and the box to type in are 1.4 of it | `0.625rem` |
| `--chat-corner-shape` | The shape of every corner that is not fully round: any CSS `corner-shape`. `squircle` looks tighter than `round`, so raise `--chat-radius` with it, to about `0.875rem` | `round` |
| `--chat-badge-bg`, `--chat-badge-text` | The questions-left pill | `--chat-panel-alt`, `--chat-text-muted` |

`src/app/theme.css` sets every one of them for the standalone site, and reads
as a worked example.

**Fonts** — by default the chat is in the host page's font: it inherits, like
any other text on the page. To choose, set these on the element too:

| Variable | Meaning | Unset |
| --- | --- | --- |
| `--chat-font` | The text's font family. | The host's font. |
| `--chat-font-weight` | The text's weight. | The host's weight. |
| `--chat-font-title` | The header title's family. | `--chat-font`. |
| `--chat-font-title-weight` | The title's weight. | `600` |
| `--chat-font-title-size` | The title's size. | `1.25rem` |
| `--chat-font-message` | The bubbles' family. | `--chat-font` |
| `--chat-font-message-weight` | The bubbles' weight. | `--chat-font-weight` |
| `--chat-font-message-size` | The bubbles' size. The input follows it, never below `1rem`. | `1rem` |
| `--chat-font-input` | The family of the text being typed. | `--chat-font` |
| `--chat-font-ui` | The small print: the questions-left pill, the bar over code. | `--chat-font` |
| `--chat-font-code` | Code in a reply. | The system's monospace. |

```css
workchat-chat {
  --chat-font: "Inter", system-ui, sans-serif;
  --chat-font-title: "Fraunces", serif;
}
```

The host loads the font, not the element. An `@font-face` inside a shadow
root is ignored, so a face has to be declared in the host's document — its
stylesheet, a Google Fonts link, next/font — and the variables name it. Give
the family a fallback stack, as above; the element adds none of its own.

**Sizing** — the element fills its container and sets no height of its own
beyond `100%`. Give the container one, or give the element one, or it
collapses.

Its layout responds to the space it is given, not to the window. The card
caps at 700px tall once the chat is 40rem wide, and fills its container when
narrower — so a chat in a small dialog on a large screen fills the dialog, as
it would on a phone.

## Building

```bash
cd frontend && npm install && npm run build:embed
```

Writes `frontend/public/embed.js`, which the deployment serves at `/embed.js`.
`npm run build` builds it before `next build`, and `build:standalone` goes
through `npm run build`, so a deploy cannot ship an HTML change without the
matching element. `npm run watch:embed` rebuilds on change, components and
stylesheets included.

There is no separate install for the embed: it builds with the app's own
esbuild and React, against the app's `tsconfig.json`. One React, one version of
the chat. Needs Node 20+, same as Next.

The stylesheet is plain CSS, joined rather than copied. `embed/src/embed.css`
imports `globals.css`, esbuild makes one sheet of them in a plugin, and `:root` is
rewritten to reach `:host` — inside a shadow root there is no `:root` to
declare a palette on. The result is adopted by the shadow root, so the host
page's stylesheets are untouched in both directions.

## Testing it with the site

The contract is unpinnable by design: the site loads `/embed.js` at runtime and
has no version to hold back on. So the only thing that can catch it moving is
the site's own suite, run against a bundle from here.

```bash
npm run test:contract                        # ../website
WEBSITE_DIR=/path/to/site npm run test:contract
```

Builds the element and runs the site's Playwright tests against that exact
file. Rename an attribute, an event, a state, a part or a `--chat-*` variable and it
goes red here, in this repo, before the change is deployed to a site that
cannot pin a version of it. It needs a checkout of the site with its dependencies
installed, and nothing else — no database, no key, no stack. The backend stays
mocked, because what is being checked is this element's surface.

The site keeps its own copy of the contract in `types/workchat.d.ts` and a
stand-in element in `e2e/fixtures/`. When the stand-in passes and the real
bundle does not, this is what changed.

### The whole thing, for real

For the times the question is not the contract but whether it works. From the
site's repo:

```bash
npm run dev:stack
```

Brings up the database, the backend and this frontend, builds the element into
`public/`, mints a claim link and starts the site against all three — then
prints a URL to open. The site's `scripts/dev-stack.mjs` drives it; everything is
real, including the model, so a question there costs an API call and one of
the link's allowance.

It overlays `docker-compose.embed.yaml` onto the stack, which widens the
backend's dev CORS list to the site's port. That is a compose `environment`
entry rather than an edit to `backend/.env`: it beats the env file, nothing on
disk changes, and leaving the overlay off puts the list back.

For an inner loop, leave it running and use `npm run watch:embed` here — the
element rebuilds on every change, components included, and the site picks it
up on reload.

### In CI

`npm run test:contract` is what a job would run, after `npm run build:embed`
and a checkout of the site beside this repo. It is not wired up: the site is a
separate repository, so the job needs credentials to check it out, and a token
is not something to add on somebody's behalf.

## Deploying

- **Cache** `/embed.js` short and revalidated — `Cache-Control: public,
  max-age=60, must-revalidate`. It is the entry point; cache it for a year and
  a release reaches nobody. Everything is bundled into this one file, so there
  are no chunk paths to keep stable.
- **CORS on `/embed.js` itself**, not only on the API: it is loaded as a
  module script from another origin, and a module script without
  `Access-Control-Allow-Origin` is blocked before it runs. The failure is
  silent in the network panel's usual reading — the file downloads, the
  element never registers.
- **CORS on the API**: embedded on mringdal.com, the backend calls are
  cross-origin.
  Allow that origin with credentials, and keep the session cookie `SameSite=Lax`
  — same site, different subdomain, so it still travels.
- **Test** what the host actually gets: a Playwright test that loads a page
  with the script tag and the element, and asserts a reply arrives and the
  usage event fires. The standalone suite will not catch a break in the
  element.

## What it does not touch

The element passes `ownsViewport={false}`, so the chat leaves the host page's
`<html>` alone. Standalone, `useViewportHeight` measures the visual viewport
and writes `--app-height` there, which is what keeps the composer above an iOS
keyboard. Embedded there is nothing to write it for — the rule that reads it
is `html { height: var(--app-height) }`, and a shadow tree has no `html` — and
the keyboard is the host's layout problem. The element adopts one stylesheet
into its own shadow root and otherwise leaves the document as it found it.

`frame="page"` is chat.mringdal.com's own layout: the transcript and composer
keep their reading column, and the host paints the band behind them. The
element's box is `--chat-bg`; set it to the band's colour, or the element's
background to `transparent`.

## Corners

A browser that cannot draw `--chat-corner-shape` draws round corners, as
before. A host that draws on `composer` with a pseudo-element, taking its
corners with `border-radius: inherit`, needs `corner-shape: inherit` beside it
before it sets the variable: the radius alone leaves a round ring on a squircle.

## Pictures and videos

A reply can show media from the CV, loaded from `api-url`. A host whose
Content-Security-Policy limits `img-src`, `media-src` or `connect-src` has to
allow that origin in each, or the rows appear with empty stills.

One opens in a modal `<dialog>` inside the shadow root, which covers the whole
window whatever box the chat is in. It keeps its own Escape: a host that closes
the chat's dialog on that key does not see it while a picture is open.

## Guest trials

When the backend has trials switched on, a visitor with no `claim` is offered a
few questions instead of being told to find a link. The element asks the
backend whether to offer one and handles all of it — the button, the
proof-of-work, the session — so a host page sets nothing and changes nothing:
the contract above is unchanged. Turning trials off is a backend setting.

The proof-of-work runs in a Web Worker made from a `blob:` URL, since a worker
script must be same-origin with the host page and this bundle is not. A host
whose Content-Security-Policy has no `worker-src blob:` (or `script-src blob:`)
still works: the element falls back to solving on the main thread, in short
slices. Either way it needs a secure context — https, or localhost — because
it hashes with `crypto.subtle`.

## Known gaps

- No `greeting` attribute. Overriding the opening message means changing
  `lib/greeting.ts` and `useTranscript`, which decide what it says from the
  session status — not something the element can pass through.
