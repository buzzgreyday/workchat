# Deployment

The stack is served by Caddy (automatic Let's Encrypt certificates) in front of
the Next.js frontend and the FastAPI backend. Nothing is tied to a particular
domain — you set yours in `backend/.env`. The author's instance runs at
https://chat.mringdal.com; every command below uses your own `SITE_DOMAIN`.

```
Internet ──▶ Caddy (443/80) ──┬─▶ frontend:3000 (Next.js)
                              └─▶ backend:8000  (FastAPI, /api/*)
                                    │
                                    └─▶ db:5432 (Postgres)
```

## Prerequisites

- A host with Docker + Docker Compose and public IPv4/IPv6.
- DNS: an `A` (and ideally `AAAA`) record for your hostname, pointing at the
  host. Caddy cannot obtain a certificate until this resolves.
- Ports **80** and **443** open on the host firewall — Caddy needs 80 for the
  HTTP-01 challenge and 443 for HTTPS/HTTP-3.

## First deployment

Every step is required. Skipping the system prompt or the `.env` symlink stops
the stack from starting at all.

```bash
git clone https://github.com/buzzgreyday/workchat.git && cd workchat
```

- [ ] **1. Secrets.** Generate each with `openssl rand -hex 32`, and add your
      real `OPENAI_API_KEY`.
      ```bash
      cp backend/.env.production.example backend/.env
      $EDITOR backend/.env   # JWT_SECRET, TOKEN_HASHING_SECRET, ADMIN_KEY,
                             # POSTGRES_PASSWORD, OPENAI_API_KEY
      ```

- [ ] **2. Your domain.** In the same file, set all four to the hostname you
      control. They must agree. The Caddyfile and compose file read the first
      two, so there is no tracked file to edit:
      - `SITE_DOMAIN` — Caddy site address, e.g. `chat.example.com` (no scheme)
      - `API_DOMAIN` — the API's own host, e.g. `api.example.com` (no scheme).
        Same Caddy, same backend; the frontend is built to call it. Needs its
        own DNS record pointing here. Must share the registrable domain with
        the pages that call it, for the SameSite=Strict refresh cookie
      - `ACME_EMAIL` — where Let's Encrypt sends expiry and problem notices
      - `BASE_URL` — e.g. `https://chat.example.com`, used in QR-code token links
      - `ALLOWED_HOSTS` — e.g. `https://chat.example.com`, CORS origins (scheme required)

- [ ] **3. The `.env` symlink.** Compose reads `env_file` for the *containers*,
      but separately needs a `.env` beside the compose file to interpolate
      `${POSTGRES_USER}` etc. in the compose file itself. Without it every
      compose command fails with `required variable POSTGRES_DB is missing a
      value` unless you pass `--env-file backend/.env` by hand.
      ```bash
      ln -s backend/.env .env
      ```

- [ ] **4. The system prompt.** Gitignored, and the backend **will not start**
      without it — `Settings` reads it at startup and raises if it is missing or
      empty.
      ```bash
      cp backend/resources/system-prompt.md.example backend/resources/system-prompt.md
      $EDITOR backend/resources/system-prompt.md
      ```

- [ ] **5. Your content.** `backend/resources/` ships with the author's CV.
      **Replace every `.md` file with your own**, or the site will answer
      questions about someone else. `contact.md` is gitignored and must be
      created.
      ```bash
      cp backend/resources/contact.md.example backend/resources/contact.md
      $EDITOR backend/resources/contact.md
      $EDITOR backend/resources/*.md
      ```
      The greeting and the browser tab are the other half of that — they name
      you, and they default to the author. Set these in `backend/.env`:
      ```
      OWNER_NAME=Your Name
      OWNER_PRONOUNS=they   # or he, or she
      OWNER_GITHUB_URL=https://github.com/your-handle
      OWNER_LINKEDIN_URL=https://linkedin.com/in/your-handle
      OWNER_WEBSITE_URL=https://your-site.example
      ```
      The frontend reads them per request, so changing one later is
      `docker compose -f docker-compose.prod.yaml restart frontend` — no
      rebuild. A link left empty is omitted rather than rendered dead.

- [ ] **6. Bring the stack up.** The first run also builds `caddy/` from source
      (adding the rate-limit module via `xcaddy`), which pulls a fair amount of
      Go modules — expect this to take a few minutes longer than the rest.
      ```bash
      docker compose -f docker-compose.prod.yaml up -d --build
      ```
      The backend scans `backend/resources` into memory as it starts. There is
      no index to build and no ownership to fix: the mount is read-only and
      nothing in the container writes to it. If the scan finds no records the
      backend exits rather than serving, so `--wait` fails here instead of the
      site going live with nothing to answer from.

- [ ] **7. Verify** — see below.
- [ ] **8. Mint your first access token** — see "Issue an access token".
- [ ] *(Optional)* Set up a nightly `pg_dump` cron — see "Backups".

Caddy provisions a Let's Encrypt certificate on the first request to your
`SITE_DOMAIN`. Certificates live in the `caddy_data` volume, so restarts do not
re-issue them — which matters, because Let's Encrypt rate-limits duplicate
certificates to 5 per week.

Alembic migrations run automatically in the backend entrypoint, so a fresh
database is created and brought to head with no manual step.

## Verify

```bash
docker compose -f docker-compose.prod.yaml ps
curl -I https://chat.example.com          # your SITE_DOMAIN
curl    https://chat.example.com/api/health
```

## Update to a new release

```bash
git pull
docker compose -f docker-compose.prod.yaml up -d --build
```

That is the whole procedure, and it is what the GitHub deploy workflow already
runs on a push to `main`.

It used to be four commands whose order was load-bearing, because the index was
a gitignored artifact built by hand after the restart. A release that changed a
CV record left the site answering from the previous index until someone
remembered — and `/health` passed throughout, so nothing surfaced it. The
backend scans the markdown at startup now, so the restart *is* the rebuild. The
`chown` went with it: the container no longer writes to `backend/resources`, and
the mount is read-only.

**Editing a record on the server still needs a restart.** The corpus is read
once, at startup, so a typo fixed in `bio.md` reaches the site on
`docker compose -f docker-compose.prod.yaml restart backend` and not before.

Afterwards `git status` should be clean. `skills.md` is tracked and generated —
by `python -m app.build_skills`, run locally and committed like any other
source. The server never runs it. If it shows as modified after a pull, the
committed copy was generated from different content; regenerate it locally and
commit that rather than leaving the working tree dirty for the next `git pull`
to collide with.

## Issue an access token

Run this from the host, against your public URL. `ADMIN_KEY` is read out of
`backend/.env` rather than assumed to be in your shell:

```bash
curl -s -X POST https://chat.example.com/api/admin/issue-token \
  -H "X-Admin-Key: $(grep '^ADMIN_KEY=' backend/.env | cut -d= -f2-)" \
  -H "Content-Type: application/json" \
  -d '{"subject":"Jane Doe","job_title":"CTO","company":"Acme","email":"jane@acme.com","phone":"","expires_in_seconds":604800,"max_queries":50,"type":"token"}'
```

Not `docker compose exec backend curl …`: the backend image is
`python:3.13-slim` and ships no curl, and `$ADMIN_KEY` in that form would be
expanded by the host shell (where it is unset) rather than inside the
container, sending an empty header and getting a 401.

## Guest trials

Off until you turn them on. In `backend/.env`:

```bash
TRIAL_ENABLED=1
TRIAL_SECRET=$(openssl rand -hex 32)   # paste the value, not the command
```

then `docker compose up -d backend`. The chat starts offering "Try it" to
visitors without a link: a few questions (`TRIAL_MAX_QUERIES`, 3), once per IP
address per day, at most `TRIAL_DAILY_LIMIT` (50) trials a day for everyone —
so the most a day of strangers can cost is the product of the two. A
proof-of-work in the visitor's browser (`TRIAL_POW_MAX_NUMBER`) makes each one
cost a script something. All optional settings are listed in
`backend/.env.production.example`.

The address is read from `X-Forwarded-For`, which `docker-compose.prod.yaml`
allows (`TRUST_PROXY_HEADERS`) because Caddy is the only way in and writes that
header itself. Do not set it anywhere the backend's port is reachable directly:
the header would be whatever a client chose to send. What is stored about an
address, and for how long, is in [privacy.md](privacy.md#guest-trials).

To turn trials off again, unset `TRIAL_ENABLED` and restart the backend; the
endpoints answer 404 and the chat goes back to asking for a link.

## GitHub in the chat

Off until you give it a token and an owner. The chat can then read your public
repositories — files, commits, code search — to show the code behind something
the CV says, and answer with statistics about them: repositories, language
shares, a year's contributions. Reading goes through GitHub's hosted MCP server;
the statistics are counted inside the backend. Nothing new runs on the host.

1. Create a **fine-grained** personal access token at
   github.com → Settings → Developer settings: resource owner yourself,
   **Public repositories (read-only)**, no other permissions, an expiry you will
   remember to renew.
2. In `backend/.env`:
   ```
   GITHUB_MCP_TOKEN=github_pat_…
   GITHUB_OWNER=your-github-handle
   ```
   `GITHUB_OWNER` is the only account whose repositories the chat may read or
   search. Nothing in the repository names one, so a fork reads its own
   owner's code and never the author's.
3. `docker compose -f docker-compose.prod.yaml up -d backend`. The log says
   `Tool server connected` twice, for `github_stats` and `github`, with their
   tools listed; without the token or the owner both say `Tool server skipped`.

What it may read is in `backend/tool-servers.json`: which tools, and how long a
result may be. The statistics are under `in_process.github_stats`; set its
`enabled` to `false` to keep reading code but drop the statistics. Both share
the one token. Its `options` also hold the REST and GraphQL addresses (both
change for GitHub Enterprise: `…/api/v3` and `…/api/graphql`; setting the first
without the second stops startup, since the default would send the token to
github.com), how long and how many results are cached, and the request
timeout; a wrong value stops startup with the option named. Each server's
`connection` block sets how long it may take to connect and to answer one call,
how soon it is retried while unreachable, and how far that backs off
(`retry_max_seconds`). Any string there may say `${VAR}` and is filled from the
environment, which is how the owner gets in. `TOOL_SERVERS_PATH` points at a
different file. The file is part
of the image, so changing it takes a rebuild — which a deploy does anyway.

If GitHub is down at startup the backend starts without it, says so in the
log, and keeps trying — after `retry_seconds` (30 by default), then backing off
to at most `retry_max_seconds` (600); the log says `Tool server connected` when
it comes back, and no restart is needed. What reaches GitHub is in
[privacy.md](privacy.md#github).

### How much tool output a conversation keeps

Tool results the model has already read — files, search results, statistics,
from earlier turns or this question's earlier rounds — go back to it within a
budget set per kind of grant, in the `budget` section of
`backend/tool-servers.json`:

```json
"budget": { "tool_results_chars": { "link": 40000, "trial": 25000 }, "trim_to_fraction": 0.5 }
```

Over it, the oldest are replaced with a short note — down to `trim_to_fraction`
of the budget, so it happens rarely — and the model fetches again if it needs
them; the last two rounds of a question always go in whole. Lower a number to
cut the cost of long conversations, but not below the largest
`max_result_chars` a server declares: startup refuses that, since one fetched
result could then never stay. `trial` falls back to `link` if left out.
`TOOL_RESULTS_BUDGET`, from before this section existed, stops startup if set. To change it without a
rebuild, write `"link": "${LINK_TOOL_BUDGET}"` and set that in `backend/.env` —
a budget whose variable is unset stops startup rather than guessing.

## Read what hirers asked

Chat turns are stored in Postgres and read through the admin API, using the same
`ADMIN_KEY` as token issuance:

```bash
KEY=$(grep '^ADMIN_KEY=' backend/.env | cut -d= -f2-)

# Recent conversations, newest activity first
curl -s https://chat.example.com/api/admin/conversations -H "X-Admin-Key: $KEY"

# One conversation in full
curl -s https://chat.example.com/api/admin/conversations/<id> -H "X-Admin-Key: $KEY"

# Erase one conversation's content, keeping counts and timings
curl -s -X POST https://chat.example.com/api/admin/conversations/<id>/redact \
  -H "X-Admin-Key: $KEY"
```

`/admin/conversations` accepts `limit` (1-200, default 50), `offset`, `company`
and `since`.

These return hiring managers' questions verbatim, protected by one static header
secret. Caddy rate-limits `/api/admin*` to 20 requests per minute per IP, but if
you want defence in depth, restricting `/api/admin*` to a known source address at
the Caddy layer is the obvious next step — deliberately not configured here,
since a wrong address locks you out of minting tokens.

Every route that costs something is metered per client IP:

| Zone | Path | Limit | Why |
| --- | --- | --- | --- |
| `admin_zone` | `/api/admin*` | 20/min | Mints and revokes credentials |
| `auth_zone` | `/api/v2/auth*` | 30/min | Writes rows; a claim link is worth guessing at |
| `chat_zone` | `/api/chat*` | 30/min | Every call bills OpenAI |
| `session_zone` | `/api/session` | 60/min | One indexed read, no write, no model call |

**These are deliberately loose, and none of them is the access control.** That is
the signed token, the per-grant query quota and the single-use claim — and unlike
an IP counter, none of those can be confused by two people sharing an address. The
limiter only exists to cap cost and noise, so the numbers are set where they will
not fire on a real visitor: an attacker without a valid token gets a 401 before any
of this costs anything, while turning away a hiring manager is a real loss.

Sizing assumes a **shared egress IP**, which is the normal case here — a company's
hiring managers reach the site from behind one NAT address, so several people
claiming links in the same minute is ordinary use, not abuse. `session_zone` gets
the most headroom because it is the cheapest call and the most frequent: every page
load, every reload and every token rotation asks it how many questions are left.

**The keying breaks silently behind a proxy.** `key {remote_host}` is the true
client address only because Caddy terminates TLS directly. Put Cloudflare, a load
balancer or another reverse proxy in front and `remote_host` becomes *that* host,
collapsing every visitor into a single counter — the first busy visitor then
rate-limits everyone else. Nothing errors; it just starts refusing people. If you
ever front this, set `trusted_proxies` and key on the forwarded client address
instead:

```
key {http.request.header.CF-Connecting-IP}   # or X-Forwarded-For, per your proxy
```

Clients are told apart from the backend's own 429 by the response body: the backend
sends `{"detail": "Query limit reached"}` when a grant is spent, the limiter sends
none. The frontend keys off that, so a rate-limited visitor is asked to wait rather
than told their questions are gone.

**Content is scrubbed after 30 days.** Add the purge to the same crontab as the
backup, which is root's:

```
30 3 * * * /usr/bin/flock -n /tmp/workchat-purge.lock /opt/ai-cv/scripts/purge-chat-content.sh >> /var/log/workchat/purge.log 2>&1
```

Override the window with `CHAT_RETENTION_DAYS` in `backend/.env`. See
`docs/database.md` for the erasure order and the backup caveat.

**Expired sessions are pruned too.** Only relevant once you issue `version=2`
links — `refresh_tokens` stays empty otherwise — but harmless to add either way:

```
45 3 * * * /usr/bin/flock -n /tmp/workchat-sessions.lock /opt/ai-cv/scripts/purge-expired-sessions.sh >> /var/log/workchat/purge.log 2>&1
```

Override the tail it keeps with `SESSION_GRACE_DAYS`.

**Guest-trial rows go when their day ends.** Only relevant with
`TRIAL_ENABLED`, harmless otherwise. The backend already drops earlier days
whenever a trial is requested; this makes it true on a day nobody asks. It runs
just after midnight UTC. The host's clock is on UTC, so the entry needs no
`CRON_TZ`; set `CRON_TZ=UTC` above it if that ever changes.

This one and the next belong in the `deploy` user's crontab, not root's. `deploy`
can run Docker, so they don't need root. It can't write to `/var/log/workchat`, so
they log to `~/logs`, which has to exist first:

```
5 0 * * * /usr/bin/flock -n /tmp/workchat-trials.lock /opt/ai-cv/scripts/purge-trial-requests.sh >> $HOME/logs/purge-trials.log 2>&1
```

**Question keys go after a day.** Each holds a hash of a question, kept only so a
failed one can be retried for free. Also in `deploy`'s crontab:

```
50 3 * * * /usr/bin/flock -n /tmp/workchat-question-keys.lock /opt/ai-cv/scripts/purge-question-keys.sh >> $HOME/logs/purge-question-keys.log 2>&1
```

All four scripts take `--dry-run`, which counts instead of writing.

**Revoking access.** `POST /api/admin/tokens/{token_id}/revoke` with your admin
key kills a grant and every session under it, v1 links included. Revoking the
grant is the part that matters for a v2 link: cutting sessions alone would leave
anyone still holding the claim URL able to open a fresh one.

## CI/CD

`.github/workflows/ci.yml` runs on every push and pull request: backend types
(mypy) and tests, frontend types, lint and production build, an
apply-and-drift-check of the migrations against a real Postgres, a Caddyfile
adapt using the custom rate-limit build, a secret scan over the full history, and
both Docker images.

`.github/workflows/deploy.yml` then deploys **main** to production automatically.
It triggers on CI *completing successfully*, not on push — `workflow_run` is what
orders the two, where `on: push` would race them.

### Secrets it needs

Set these under **Settings → Secrets and variables → Actions**. Until every one
of them exists the deploy job logs a warning and skips, so merging to main stays
green while this is unconfigured.

| secret | what it is |
| --- | --- |
| `DEPLOY_HOST` | Hostname or IP of the server |
| `DEPLOY_USER` | SSH user with permission to run `docker compose` there. Use a dedicated non-root account — see below |
| `DEPLOY_SSH_KEY` | Private half of a keypair whose public half is in that user's `authorized_keys` |
| `DEPLOY_KNOWN_HOSTS` | Output of `ssh-keyscan <host>`, pinning the host key |

And as **variables** (not secrets — neither is sensitive):

| variable | default | what it is |
| --- | --- | --- |
| `DEPLOY_REPO_DIR` | `/opt/ai-cv` | Checkout on the server |
| `DEPLOY_HEALTH_URL` | *(unset)* | URL polled after deploying; unset means deploy without verifying |

### The deploy account

Deploy as a dedicated non-root user. The key sits in GitHub Actions secrets, so
its blast radius is whatever that account can do; as root that is everything on
the box, and there is no reason for CI to need that much.

```bash
useradd --create-home --shell /bin/bash deploy
usermod -aG docker deploy          # docker group == able to run the stack
usermod -p '*' deploy              # no password can authenticate
```

Use `usermod -p '*'`, **not** `passwd -l`. Both look like "lock the account", but
`passwd -l` writes `!` to the shadow field and sshd then refuses the account
outright — key and all — logging `User deploy not allowed because account is
locked`. `*` means no password can ever authenticate while leaving key auth
working, which is what a deploy account wants.

The checkout has to live somewhere that user can own, so it is `/opt/ai-cv`
rather than under `/root`. Moving it is safe because `docker-compose.prod.yaml`
pins `name: ai-cv` — the compose project name, the container names and the
`ai-cv_postgres_data` volume all come from that, not from the directory. Without
that pin, moving the directory would rename the project and silently start
against an empty database.

Two things follow the move: `chown -R deploy:deploy` on the checkout, and the
crontabs of root and `deploy`, whose backup and purge entries carry absolute paths.

`scripts/setup-deploy-secrets.sh` does all six in one go — mints the key,
installs it, pins the host key, proves the key can actually run `docker compose`
there, and sets everything:

```bash
scripts/setup-deploy-secrets.sh --host chat.example.com --user deploy
scripts/setup-deploy-secrets.sh --host chat.example.com --user deploy --dry-run   # look first
```

It needs the GitHub CLI (`gh auth login`). Values reach `gh` on stdin rather than
as arguments, so none of them lands in `ps`, your shell history or your
scrollback, and the private key is never printed at all. It refuses to write a
key inside the repository: `.gitignore` covers `id_ed25519*` and `*.pem`, but the
surest way not to publish a private key is not to create one next to a public
checkout.

By hand, if you would rather:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/workchat_deploy -C "github-actions deploy"
ssh-copy-id -i ~/.ssh/workchat_deploy.pub <user>@<host>
ssh-keyscan <host>            # -> DEPLOY_KNOWN_HOSTS
cat ~/.ssh/workchat_deploy    # -> DEPLOY_SSH_KEY (the private half)
```

Either way, give that key the narrowest access you are willing to: it can restart
production.

### Releases

After a successful deploy, a third job tags and publishes a GitHub Release — but
only if the version changed. It reads `version` from `backend/pyproject.toml`; if
`v<version>` is not already released it creates the tag and a release with
auto-generated notes, and otherwise says so and stops.

The number stays your decision. Nothing infers it from commit messages, so
cutting a release is the same `chore(release):` commit you already make:

```bash
# bump the version, commit, merge to main
sed -i 's/^version = ".*"/version = "0.2.0"/' backend/pyproject.toml
git commit -am "chore(release): 0.2.0"
```

The release runs **after** the deploy, and only when the deploy actually ran —
the deploy job reports whether it deployed or skipped for missing secrets, and
the release job checks that. So a tag on GitHub always means the same thing: it
built, it deployed, and it answered a health check. A release that was never
deployed would be worse than no release, because it reads as a claim about
production that is not true.

### Why the deploy job is written the way it is

This repository is public, which makes two things load-bearing rather than
stylistic:

- **Secrets reach the shell through `env:`, never `${{ }}` inside `run:`.**
  Interpolating a secret into a `run:` block pastes the value into the generated
  script, where a trace or a crafted argument can surface it; masking only covers
  what the runner recognises on the way out.
- **The job checks the run came from this repository and was not a pull request.**
  `workflow_run` is privileged — it executes in the base repo with secrets no
  matter who triggered the run it followed. The `branches: [main]` filter alone
  is not enough, because anyone can fork, push a branch named `main`, and open a
  PR whose CI run then carries `head_branch: main`.

The CI workflow itself uses no secrets at all, which is what makes it safe to run
on pull requests from forks. Keep it that way: a check that needs a credential
belongs in the deploy workflow or behind an environment.

### The approval gate

The deploy job declares `environment: production`, and that environment carries a
required reviewer. A green CI run on `main` therefore *queues* a deployment and
waits — the run sits in `waiting` until someone approves it from the Actions tab.
Remove the reviewer in repo settings to make deploys automatic again; neither
direction needs the workflow edited.

The environment is also restricted to the `main` branch. The workflow's own
`workflow_run` trigger already filters on `main`, but `workflow_dispatch` does
not, and that filter is a branch name rather than a guarantee about which branch
holds the secrets. The environment policy is the backstop.

Approving from the CLI needs a JSON body — the obvious `-f environment_ids[]=…`
form sends a string where the API wants an integer, and the call silently
no-ops:

```bash
gh api -X POST repos/<owner>/<repo>/actions/runs/<run-id>/pending_deployments \
  --input - <<'JSON'
{ "environment_ids": [<id>], "state": "approved", "comment": "…" }
JSON
```

---

## Other sites on this host

This stack's Caddy holds ports 80 and 443, so any other site on the same host
has to be served through it. It does that without this repo knowing about
them: the Caddyfile ends with

```
import /etc/caddy/sites/*.caddy
```

and `docker-compose.prod.yaml` mounts `CADDY_SITES_DIR` (default
`./caddy/sites`) there, read-only. The directory is empty in this repo, and a
glob that matches nothing imports nothing, so a host with no other sites runs
exactly as it did.

Another project joins by doing three things on the host:

1. **Join this stack's network**, `ai-cv_default` — named after the pinned
   project, so it is stable. In its own compose file:
   ```yaml
   networks:
     edge:
       external: true
       name: ai-cv_default
   ```
   and give its service an alias no service here uses, so Caddy can reach it
   by name (`frontend`, `backend`, `db` and `caddy` are taken).
2. **Write `<name>.caddy`** into the sites directory, with a site block that
   names its host. Never a bare block: that would be a catch-all in front of
   this site.
3. **Reload Caddy** — graceful, no restart, and a config that does not parse
   is refused with the running one kept:
   ```bash
   docker exec ai-cv-caddy-1 caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
   ```

Certificates for the new host are issued on the reload, like this stack's, so
its DNS has to point here first.

Two things to know once another site has joined:

- **`docker compose down` here warns** that it cannot remove `ai-cv_default`
  while the other site's container is attached. The network stays, and the
  next `up` reuses it. Deploys use `up`, not `down`, so they never see this.
- **A broken `.caddy` file stops Caddy from starting** on its next restart,
  and with it this stack. The reload refuses one, so a site that reloads after
  writing its file finds out then; if the reload fails it should put its
  previous file back.

If a page on the other site embeds the chat, its origin also goes on
`ALLOWED_HOSTS` in `backend/.env` — see `frontend/EMBED.md`.

## Logs

```bash
docker compose -f docker-compose.prod.yaml logs -f caddy
docker compose -f docker-compose.prod.yaml logs -f backend
docker compose -f docker-compose.prod.yaml logs -f frontend
```

## Backups

The Postgres data lives in the `postgres_data` volume. The variables must expand
*inside* the container, so wrap the command in `sh -c` with single quotes —
otherwise your host shell substitutes them, they are empty there, and `pg_dump`
fails with `role "root" is not permitted to log in` while leaving a 0-byte file
behind:

```bash
docker compose -f docker-compose.prod.yaml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > backup-$(date +%F).sql

# Always check the dump is non-empty before relying on it.
ls -lh backup-*.sql
```

`*.sql` is gitignored, so a dump written into the checkout will not dirty the
working tree or risk being committed — the dumps carry real hirer details and
token rows. Move it off the host once taken; a backup sitting on the machine it
protects is not a backup.

### Restoring the database

The dumps are plain SQL, so a restore needs an empty database: loaded over
existing tables, the first `CREATE TABLE` fails. The database is dropped and
made again rather than dumped with `--clean`, so that nothing from the old one
is left beside the restored one.

Run this on the host, from `/opt/ai-cv`. The chat is down from the first command
to the last:

```bash
DUMP=~/db-2026-12-29.sql.gz   # the backup to restore
gzip -t "$DUMP"               # stop here if this complains

docker compose -f docker-compose.prod.yaml stop backend
docker compose -f docker-compose.prod.yaml up -d --wait db

# What is there now, kept until the restore has been checked.
(umask 077; docker compose -f docker-compose.prod.yaml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/before-restore.sql)
ls -lh ~/before-restore.sql   # stop here if it is empty and should not be

docker compose -f docker-compose.prod.yaml exec -T db \
  sh -c 'dropdb --force -U "$POSTGRES_USER" "$POSTGRES_DB" &&
         createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'

gunzip -c "$DUMP" | docker compose -f docker-compose.prod.yaml exec -T db \
  sh -c 'psql -X -q -v ON_ERROR_STOP=1 --single-transaction \
         -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

`psql` carries on past errors by default and exits as if all were well.
`ON_ERROR_STOP` with `--single-transaction` makes it all or nothing: a load that
fails leaves the database empty, not half full.

**A restore also undoes every deletion since the dump.** Purge again before the
backend starts, or text past its retention is back in the live database:

```bash
scripts/purge-chat-content.sh
scripts/purge-expired-sessions.sh
scripts/purge-question-keys.sh
scripts/purge-trial-requests.sh

docker compose -f docker-compose.prod.yaml up -d backend
```

No script knows about what was done by hand. A token revoked after the dump
works again, and a conversation redacted or a person erased after it is back:
do those again too. Then delete `~/before-restore.sql`, which holds everything
the purges just removed.

The backend migrates at startup, so a dump older than the code is brought to
head by itself. A dump *newer* than the code is not: deploy the matching version
first. On a rebuilt host, `POSTGRES_USER` in `backend/.env` must be the one the
dump was made with, because the dump gives its tables to that role by name.

To check that a backup restores without touching the server, load it into a
throwaway container on a workstation, with no network and its data in memory:

```bash
docker run -d --name restore-test --network none \
  --tmpfs /var/lib/postgresql/data -e POSTGRES_USER=<as in .env> \
  -e POSTGRES_DB=chat -e POSTGRES_PASSWORD=throwaway postgres:16-alpine
sleep 10   # the first start sets the database up, then restarts it
gunzip -c "$DUMP" | docker exec -i restore-test sh -c 'psql -X -q \
  -v ON_ERROR_STOP=1 --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
docker rm -f restore-test
```

### The private resource files

`backend/resources/system-prompt.md` and `contact.md` are gitignored. They are
therefore in no commit and no clone, and the production host is their only
copy — if the server is lost, they are gone, and the backend **will not start**
without a system prompt (see step 4 of "First deployment").

Run this from your workstation, not the server; a backup that lives on the box
it is protecting is not a backup:

```bash
scripts/backup-private-resources.sh
```

It writes a timestamped copy to `~/backups/workchat/`, verifies each file
against the host by SHA-256, and points `~/backups/workchat/latest` at the run.
It exits non-zero and skips the `latest` symlink if anything mismatches, so a
truncated transfer cannot masquerade as a good backup. Override `BACKUP_HOST`,
`BACKUP_REMOTE_DIR` or `BACKUP_DEST` if your setup differs.

It connects as the deploy user, which is all the read access it needs — the
resources directory is owned by `deploy`. That wants its own alias, because the
`aicv-prod` one pins root's key with `IdentitiesOnly yes` and so cannot
authenticate as anyone else:

```
Host aicv-deploy
    HostName <your host>
    User deploy
    IdentityFile ~/.ssh/workchat_deploy
    IdentitiesOnly yes
```

`pull-backups.sh` stays on `aicv-prod`: the database dumps land in
`/root/backups`, which the deploy user cannot read.

To restore onto a rebuilt host:

```bash
scp ~/backups/workchat/latest/{system-prompt.md,contact.md} \
  aicv-deploy:/opt/ai-cv/backend/resources/
sudo chown -R 1000:1000 backend/resources   # on the host, per step 6
```

`~/backups` is still one machine. For the system prompt in particular —
unrecoverable and not reproducible from anything else — keep a second copy
somewhere off this workstation as well.

## Notes

- `NEXT_PUBLIC_API_URL` is baked into the frontend at build time as
  `https://${API_DOMAIN}`, so the chat calls the API's own host with CORS
  (`ALLOWED_HOSTS` must list `https://${SITE_DOMAIN}`). `${SITE_DOMAIN}/api`
  still proxies to the same backend. Session cookies belong to the host that
  set them, so moving the API to a new host costs every open session one
  sign-in — once, at the switch.
- `/docs`, `/redoc`, `/openapi.json` are disabled when `DEV_MODE=0`.
- The backend and Postgres are not exposed on the host — only Caddy is.
