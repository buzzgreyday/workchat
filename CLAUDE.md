# Working on workchat

The docs are the architecture — read the one that covers the change before
making it. This file is the rules for working here, not a second description
of the code.

| Doc | Covers |
|---|---|
| `docs/architecture.md` | request path, auth as a dependency, the chat turn as generators, the CV index |
| `docs/database.md` | schema and migrations |
| `docs/design.md` | the look: tokens, type, what each colour is for |
| `docs/privacy.md` | what is stored, for how long, and what purges it |
| `docs/deployment.md` | the server, CI/CD, other sites on the host, backups |
| `docs/development.md` | first run, branches, tests |
| `frontend/EMBED.md` | the `<workchat-chat>` element — a public contract (below) |

The frontend is Next.js 16 and differs from what you know: read
`frontend/AGENTS.md` and the guide in `frontend/node_modules/next/dist/docs/`
before writing frontend code.

Many decisions are recorded in module docstrings rather than the docs —
`app/services/auth/__init__.py` is the example. Read the docstring before changing a
module whose shape looks odd; it is usually odd on purpose.

## Git

- Work on a `feat/*`, `fix/*` or `chore/*` branch cut from `development`.
  Commit there.
- Push a work branch or open a pull request only when asked.
- **Merge, tag or cut a release only when told to, each time, and never push
  directly to `development` or `main`.** `main` takes pull requests from
  `development` only (CI enforces it), and a green `main` queues a production
  deploy for approval.
- Commit subjects are conventional, with a scope where one fits —
  `fix(frontend):`, `feat(embed):`, `fix(eval):`, `chore(release):` — followed
  by a plain sentence saying what is now true:
  `fix(frontend): an empty ?claim= does not linger in the address bar`.
- A release, when asked for, is one `chore(release): X.Y.Z` commit: the same
  version in `backend/pyproject.toml` **and** `frontend/package.json`, and a
  section in `CHANGES.md` in its existing voice. The repo is versioned as one
  unit. The deploy tags it once it has reached the server, if the version
  changed.

## Code

**CSS before JavaScript.** The browser already does most of what a script
would be added for, and does it for keyboards and screen readers too.

- Before adding a handler, a ref, an effect or state, check whether CSS, HTML
  or the browser's default covers it: `:has()`, a checkbox, `<details>`,
  `<dialog>`, `field-sizing`, an animation. Try it in Chromium, Firefox and
  WebKit rather than assuming.
- JavaScript is for what is left. Say in the docstring why it is needed, as
  `useViewportHeight.ts` does.

**Clean code, loosely coupled.**

- A module does one thing and is handed what it needs. It does not reach into
  another to find out: `components/view` draws code and media and knows
  nothing of the chat.
- Names say what a thing is, so the code reads without a comment. Comments
  say why.
- No nested functions. Use a method or a private function at module level.
- Nothing about the owner is hardcoded or assumed: not a name, a gender or a
  link. It comes from configuration, and the fallback assumes nothing: a name
  without pronouns gets "they".

## Checking a change

Node 22 for the frontend, from `.nvmrc` — run `nvm use` first. The shell's
default Node may be older than Next 16 accepts.

On the host — the images are built without dev dependencies, so neither
`pytest` nor `mypy` exists inside a container:

```bash
cd backend && uv run mypy && uv run pytest -q
cd frontend && npx tsc --noEmit && npx eslint && npx next build
cd frontend && npm run test:contract     # ../website's e2e suite against this bundle
cd frontend && npm run test:e2e
```

CI's browser is Chromium alone. For a change to how the chat looks, render it
in Firefox and WebKit too (see the website's CLAUDE.md for running WebKit).

After changing a SQLAlchemy model: generate the migration
(`docker compose exec backend alembic revision --autogenerate -m "…"`), read
it — autogenerate misses server defaults and renames — and commit it with the
model. CI fails on drift (`alembic check`).

The chat describes itself in `backend/resources/ai-cv-chat-app.md`, and
`roles.md` repeats its stack. A change to what the chat is built with, or what
it offers a visitor, updates those files in the same piece of work —
otherwise the chat tells hirers about a version of itself that no longer
exists. The homepage at `../website` points at resource files by name from
`lib/projects.ts`; renaming one, or changing its `type`, breaks its check
there.

After changing the tags on anything in `backend/resources/`: regenerate the
skills list (`cd backend && uv run -m app.build_skills`) and commit it. The
search index itself needs nothing; it is rebuilt at startup.

`skills.md` is generated, so two branches that regenerate it conflict. Resolve
by rerunning `build_skills` on the merged resources, never by editing the block.

### Evals

`backend/tests/evals/` measures how often the chat wrongly denies something
the CV contains. It drives a **live** backend with the real model, so every run
costs API calls — run it only when asked, or when a change is meant to move the
number. Usage, and how to pin the model being measured, is in the
`run_eval.py` docstring. Results land in `tests/evals/results/`, gitignored.

## Things that are not in the checkout

- `backend/.env`, with a `.env` symlink to it at the root. Without the
  symlink every `docker compose` command aborts.
- `backend/resources/system-prompt.md` and `contact.md` are gitignored. The
  backend refuses to start without the system prompt; copy the `.example`.
- **This repository is public.** Nothing from `.env`, the system prompt,
  `contact.md`, eval transcripts or the database goes into a commit, a PR or
  an issue.

## The embed is a contract

`<workchat-chat>` is loaded at runtime by `../website` (mringdal.com), which has
no build step in common with this repo and cannot pin a version. Its
attributes, its one event, its one state, its parts and its `--chat-*` variables, as written in
`frontend/EMBED.md`, are a public API:

- Change `EMBED.md` in the same change as the element. `npm run test:contract`
  builds the bundle and runs the website's own tests against it — the only
  check that catches the contract moving. Run it for any change to the element.
- A change to the contract also needs `types/workchat.d.ts` and
  `e2e/fixtures/workchat-chat.js` in `../website` updated — say so, and offer
  to do it there. That repo has its own `CLAUDE.md` and a different branch
  flow (`dev`, and `main` deploys without approval).
- The site runs the element in its own page, not a frame, on a sibling
  subdomain. Cookies (`SameSite=Lax`) and CORS-with-credentials depend on that;
  see the website's README before touching either.

## Writing

The docs and `CHANGES.md` have a voice: short declarative sentences that
explain *why*, not just *what*, and record the alternative that was rejected.
Match it. Update the doc that describes a behaviour in the same change that
alters it.
