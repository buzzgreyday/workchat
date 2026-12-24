# Architecture

```
Browser  ──►  Caddy  ──►  Next.js frontend        (everything but /api/*)
                     └─►  FastAPI backend  ──►  PostgreSQL
                              │                      (/api/* — prefix stripped)
                              └─►  OpenAI
```

Caddy exists only in production, where it terminates TLS, serves both halves from
one origin and rate-limits per client IP. In development the frontend (`:3000`)
and backend (`:8000`) are exposed directly, which is the one place they are not
same-origin — hence CORS being configured at all.

## A request through the backend

`app/factory.py` wires four routers and one exception handler; `app/main.py` is
the ASGI entrypoint that calls it, and nothing else. The split is what keeps
importing the application free of configuration — building a `FastAPI` reads
`DEV_MODE` and the CORS list, so a module that built one at import demanded a
configured environment from anything that touched it, tests included.

Middleware is thin on purpose: `RequestContextMiddleware` is pure ASGI so a
correlation id survives a streaming response, and CORS sits inside it.

```
route handler
  └─ verify_and_consume() in body  /chat/stream  — authenticate, spend one query
     Depends(verify)               /session      — authenticate, spend nothing
     Depends(require_admin)        /admin/*      — static header secret
        └─ services/  business logic, raising domain errors
             └─ common/exceptions.py    typed, each carrying its own status
                  └─ factory.py handler  the one place an error becomes a response
```

Auth is a **dependency, not middleware** — deliberately, and the reasoning is
recorded in the `app/services/auth/__init__.py` docstring rather than repeated
here. The short version: middleware has no dependency injection,
`verify_and_consume` spends a query and so must not run on a preflight, and the
three protected surfaces need three different checks. `/chat/stream` calls it in
the body rather than by `Depends`, because FastAPI resolves dependencies before
it reports a body that failed validation, and a spending dependency charged a
question for a request that was then refused.

The auth package is one class per reason to change: `TokenCodec` holds the
signing key and mints and decodes, `SessionService` runs the v2 claim and
refresh flow, and `Authenticator` decides what a request's bearer is worth. The
admin check is none of them — it is a different secret for a different person —
and is a plain dependency on `Settings`. The classes take plain arguments and
declare no `Depends`; their providers (`get_token_codec`, `get_session_service`,
`get_authenticator`) are built from one another by `Depends`, so overriding
`get_settings` reaches all of them and overriding one reaches every endpoint
that uses it. The alternative it replaced, one `Auth` class doing all four,
was cohesive around the signing key but changed for several unrelated reasons.

## A chat turn

Chat is streaming-only, and the turn is a pipeline of generators rather than an
object:

```
run_turn()      the model, the tool rounds, the reply  ->  domain events
  └─ recorded() passes them through, writes the transcript
       └─ route encodes each event as an SSE frame
```

Nothing in `app/services/chat/` mentions SSE and nothing in the route mentions
OpenAI. That split is the reason there is one loop: while the transport was
baked into it there were two — one yielding frames, one building a JSON body —
and six things were duplicated between them.

While a hirer waits for the first word, the stream says what is happening:
`{"type": "state", "code": "preprocessing"}` as it opens, `"composing"` before
each model call, and a `thought` naming what a round of tool calls is waiting
on — `knowledge_lookup` for the CV, `code_lookup` for GitHub, `stats_lookup` for
its statistics, whatever the tool's server is configured to say. A round's calls
run at once, so the line names the first, and moves to the first call still
running whenever that is a different kind of lookup; announcing every call up
front left it on the last one, whichever was actually slow.
Codes rather than sentences, so the wording stays with the rest of the
frontend's, and a fixed list, so what the model chose to search for never reaches
the browser. Auth, the spend and the idempotency check finish before the stream
opens, because they answer with real statuses; there is no frame for them. The
frontend shows "Sending…" until the first frame, holds each line long enough to
read, and drops a code it does not know. Only the line is held: the first word
replaces it at once.

Everything a turn accumulates lives in generator locals, so a second call cannot
inherit the first one's reply or tool counts. The previous class kept them on
the instance and relied on the route building a fresh one per request.

`ToolInvoked` and `RoundFinished` are emitted but never reach a client. They are
how the recorder knows what a turn did when it is aborted and the terminal event
never arrives — the job the mutable attributes used to do.

Everything an eval would notice is still an orderly sequence: the calls a model
asks for in one round run at once, and their results go back in the order it
asked for them.

Tool results the model has already read go back to it within a budget
(`services/chat/budget.py`), applied by the turn loop before every model call.
The number is per kind of grant, from the `budget` section of
`backend/tool-servers.json` — 40 000 characters for a link, 25 000 for a guest
trial, which any stranger can open and which is a few questions long anyway.
`answer()` picks the grant's number; the turn loop only ever sees one. "Already
read" covers earlier turns and this turn's earlier rounds alike: one question
that reads three files a round for five rounds is the same problem as a long
conversation. Over the budget, the oldest are replaced with a line naming the
tool, while every question, reply and call is kept. Dropping whole old turns
instead would have lost the replies, and "as you said earlier" with them.

Three details keep it from costing more than it saves:

- **It trims well below the limit** — to `trim_to_fraction` of it, half by
  default. Each trim rewrites early messages, and everything after a rewrite is
  billed again because the provider's prompt cache keys on the unchanged
  prefix; trimming only to just under the limit rewrote something every round.
- **The last two rounds are spared**: the one just run, which the model has not
  read and the call is for, and the one before, read only once. Without the
  second, a file fetched, read and trimmed by the next round was fetched again,
  and a turn spent its rounds re-reading.
- **No budget may be smaller than one result.** Startup refuses a budget below
  the largest `max_result_chars` any server declares, switched on or not, so a
  single fetched file always fits.

### Where the tools come from

Every tool reaches the model over MCP, the CV's own included:

```
run_turn            the loop
  └─ ModelTools     chat/model_tools.py — OpenAI's shapes: schemas, JSON arguments
       └─ ToolProvider   the one contract the chat depends on
            └─ ToolRouter     services/tools — public names, routing, a policy per server
                 └─ one MCP session per server
                      ├─ cv_entries     in this process, under retrieval: search_entry_index, read_entry_full
                      ├─ github_stats   in this process, optional: repositories, languages, contributions
                      └─ github         GitHub's hosted server, read-only, when configured
```

Nothing in `app/services/chat/` imports `mcp`, and nothing in
`app/services/tools/` imports `openai`. `backend/tool-servers.json` lists the
optional servers in two sections. A `remote` server is configuration, not code:
its URL, its headers, which of its tools to offer, which values arguments may
take, what each argument may look like, which search syntax to refuse, a cap on
result size, notes appended to a tool's results, and the progress code to show — one the frontend has words for, or startup refuses it. Searches are
kept to the owner by refusing syntax rather than reading it: parsing a query to
decide whether it stayed in bounds lost to `-user:owner`, then to
`NOT (user:owner)`, then to `user:owner OR anything`, so the operators that can
widen a query (`OR`, `NOT`, `AND`, a leading `-`, brackets) are configured as
refused patterns and what is left gets the owner's qualifier. An `in_process` server is code in this
package, named in the registry in `in_process.py`, and its entry says only
whether it is `enabled`, its options and its progress code. Each server parses
its own options — the loader checks an entry by asking the server's kind, and
knows no option names itself; switching one off
is flipping that boolean, and its entry is still checked while it is off. The
CV's server is in neither section and in no registry: it belongs to the
knowledge mode (below), which hands it to `open_tool_router` already built, so
nothing in the file can name it. Any string may say `${VAR}`, so
secrets and the owner's account come from the environment and the file names
nobody. A server needing a variable that is unset is skipped, which is how
GitHub is off by default; a file that cannot be read stops
startup. The file is checked before its variables are, so a mistake in it fails
in dev and CI, where no token is set, rather than on the first deploy that has
one. The alternative — an environment variable per setting per server — was
fine for one server and does not hold lists.

`github_stats` exists because GitHub's own server reads and lists but never
adds up, and a model totalling a list of numbers is a model getting them wrong.
It calls GitHub's REST and GraphQL APIs with the same read-only token and hands
back figures already counted — repositories, language shares, a year's
contributions — cached for an hour by default. It reports public work only, and
builds every total from public parts: GraphQL's headline totals count whatever
the token can see, private repositories included if it can see them, so each
figure is summed from the per-repository lists with private ones dropped. The
one argument that names a repository is only looked up in the owner's own list,
never put into a request, so `x/../../someone-else/project` has nothing to
resolve to. Languages come from one GraphQL query per hundred repositories
rather than a REST request each. Its REST and GraphQL addresses (separate, as
GitHub Enterprise needs), cache time and size and request timeout are options
in the file, with the defaults written out. Changing the REST address without
the GraphQL one is refused: the default GraphQL address is github.com's, and an
Enterprise token would be sent there. It asks for a *repository owner*, not a
user, so an organisation's repositories count as a person's do.

A `result_notes` entry appends a sentence to a tool's successful results —
after trimming, so a long result cannot cut it off. It exists because the place
a model weighs most is the result it just read. Asked to "show the code",
`gpt-4.1-mini` opened the right file and then described it, ending "let me know
if you want me to share the exact code": a rule in the system prompt took that
from 0 of 5 replies quoting code to 2, and firmer wording to no more; the same
rule as a note on `get_file_contents` took it to 5 of 5. The CV search's own
`note` is the same idea, and why it works.

How to use the CV's tools — search before answering, open a record only when
its summary looks relevant, search again more broadly before saying the CV is
silent, the `contact` tag for contact details — is that server's
instructions, in `knowledge/rag/cv_entries.py`. It was in the system prompt, by tool name;
the prompt is not in the repository, so renaming the tools meant editing the
server's copy by hand, and nothing noticed if that was missed. The prompt now
says what the chat is for and names no tools. At startup, any snake_case word
in it that no server offers is logged as a warning (`tools/mentions.py`) —
a warning rather than a failed start, since the prompt is prose and a word
that only looks like a tool name must not take the chat down. A server still
being retried has its prefix let through: its tools are unknown, not absent.

The CV server runs in-process over the SDK's in-memory transport. The index is
built at startup and lives here; a separate container would add a network hop
and a second thing to start in the right order, for nothing. Searching the CV
(`app/services/knowledge/rag/search.py`) still imports no vendor SDK: what the
model is shown and told about the results — the schemas, the JSON encoding, the
prose steering it toward reading an entry rather than answering from a summary
— is the server's, in `app/services/knowledge/rag/cv_entries.py`.

Servers connect at once, so startup waits for the slowest rather than the sum.
An optional server that fails to connect or to list its tools is left out,
logged, and tried again in the background on its own schedule — first after
its `retry_seconds`, the wait doubling after each failure up to its
`retry_max_seconds` — so an expensive server is not pulled along by a cheap
one's interval, and one that is down for good is asked ever more rarely. When
it answers, its tools join the list, and the schemas the model is sent are rebuilt
because the router's revision moved. The CV server failing stops startup, as an
empty corpus does; under full context there is no CV server to fail. Each server's patience — handshake timeout, call timeout,
retry interval — is its `connection` block in the file, and the call timeout
holds in-process as much as over the network. A failure is read as one of
three kinds. *Unreachable* — a connect timeout — marks the connection broken,
so a server gone dark fails calls at once rather than making each wait. *Slow*
— a read timeout — is that call's failure, and the session other hirers' calls
share is left alone. *Broken* — a closed stream, a reset, a read or write
error, DNS, TLS — ends the session and the call is retried once on a fresh
one. A server's own error is that call's too. A server whose reconnect fails is left alone for `retry_seconds`, so a GitHub outage costs a
hirer one failed lookup rather than a timeout per tool. A tool whose arguments
the policy cannot see — a search whose query is not called `query` — is not
offered at all, and a server's instructions ride on one of its tools rather
than all of them, since every description is resent with every model call. A
`repo` or `path` with `..` in it is refused by the policy's argument patterns:
the owner check sees the right owner, and the server resolves the path to
someone else's repository. Closing a connection is final — a call still running
as the application stops does not reconnect it. Each session lives in a task of
its own, because the SDK's client holds a task group that must be left from the
task that entered it — and a reconnect starts from whichever request noticed.
The reasoning behind each of these is in the `app/services/tools/` docstrings.

Where the records come from is a third thing again, in `app/services/indexing.py`:
the backend scans `backend/resources/` at startup, parses each file's frontmatter
and holds the corpus in memory. There is no build step and no artifact — twenty
files and ~46 KB of markdown cost milliseconds to read, and an index that only
exists in the process that serves it cannot go stale against one. A scan that
finds no records stops the server before it binds a port.

### How the chat knows the CV

Two ways, switched by `CV_KNOWLEDGE`, each a package under
`app/services/knowledge/`:

```
knowledge/__init__.py   build_knowledge(mode) — the one place that knows both
  ├─ contract.py        CVKnowledge: load(), tool_servers(), system_prompt_section()
  ├─ rag/               retrieval: search tools over the index
  └─ cag/               full context (default): every record in the system prompt
```

**Retrieval** (`rag`) is everything above: two tools, a search the model
drives, and records it opens one at a time. The prompt is short and the model
reads only what it asked for. Its failure is the search that missed — the
evals exist because the model asked for one word, the record used another,
and the hirer was told the CV is silent.

**Full context** (`cag`, cache-augmented generation, the default) gives the
model every record instead: about 55 KB, some fourteen thousand tokens, in the
system prompt
after the prompt itself and before the date. There is no search, so nothing can
be missed by one, and no CV tools — GitHub's, if configured, are still offered.
What keeps a long prompt on every call affordable is the provider's prompt
cache, which keys on an unchanged prefix, so the section is built once at
startup, in file-name order rather than the filesystem's, and the date that
changes daily comes after it. It runs on gpt-6-luna (`CAG_MODEL`), in
production as in dev: long context at nano's price. Retrieval keeps the
defaults it had — gpt-4.1-mini in production.

A mode contributes to a turn in exactly two places — tool servers for the
router, a section for the system prompt — and each fills one and leaves the
other empty. The turn is handed a string and a list of tools and never learns
which mode made them; the tool router is handed retrieval's server like any
server built in code and never learns it is the CV. The two packages do not
import each other. A turn with no tools at all sends no `tools` and no
`tool_choice`, both of which OpenAI refuses empty. Chosen at startup and not
per question: one mode per process is one thing an eval measures.

#### Why full context is the default

Measured, not assumed. Each arm answered the 26 eval questions three times
(24 December 2026); cost is from the token counts each model call logs, at
gpt-6-luna's $0.10 / $0.01 cached / $0.50 per million tokens and
gpt-4.1-mini's $0.40 / $0.10 / $1.60.

| arm | scorer | real mistakes | median / p90 | calls per question | per 1 000 questions |
|---|---|---|---|---|---|
| retrieval, gpt-4.1-mini (the previous default) | 75/78 | 3 | 4.9 s / 7.1 s | 2.75 | $2.19 |
| retrieval, gpt-6-luna | 72/78 | 0 | 3.0 s / 4.5 s | 3.23 | $0.52 |
| full context, gpt-6-luna | 75/78 | 0 | 1.1 s / 1.5 s | 1.00 | $0.18 |

"Real mistakes" is the scorer's failures read by hand. Mini's three are one
question — "how long has he been at iEDI?" — answered "about 3 months" for
about fifteen, every run. Every failure in the two gpt-6-luna arms was a
correct reply the scorer misread: Redis described as "light" where it wants
"lightly", "the CV doesn't list Go or Rust", which its list of denials does
not hold. The middle arm is there to separate the two changes: retrieval on
the same model was as accurate, so the accuracy is gpt-6-luna's — and the
speed and cost are the mode's.

Full context is the default because it is the fastest and the cheapest, and
no less accurate. One model call answers a question that retrieval spends two
or three on, each resending the conversation. Fourteen thousand tokens on
every call sounds like the expensive choice, and is not: the prefix never
changes, so after the first call it is served from the cache at a tenth of the
input price. Retrieval's prompts are cached too, but they are mostly the
conversation and the tool results it keeps growing. And the failure the evals
were built to catch, a search that missed, has no way to happen.

What would change it back:

- **A corpus several times larger.** The section is paid for on every call;
  at a few hundred thousand tokens the cached rate stops being small, and the
  context window becomes the limit.
- **Traffic too sparse to keep the cache warm.** The evals ran back to back,
  so the prefix was cached nearly every call. A visitor arriving after it has
  expired pays the full prompt once — about $0.0014 on gpt-6-luna, which is
  still less than a retrieval answer on mini.
- **A model without cheap cached input.** Full context's cost is mostly the
  cached rate; at full input price it would cost about three times
  retrieval on the same model.

Rerun the three arms before deciding any of these; the eval docstring says how.

#### Reading the corpus

Both read the corpus through `scan()`, which now returns the files as written.
It lowercased them while search was the only reader, and full context would
have shown the model a CV with every name in lower case; lowercasing is
matching's business and moved into `CVSearch`. Either mode refuses to start on
an empty corpus.

### Pictures and videos

A record's media are listed in a file beside it, `ai-cv-chat-app.media.yaml`
for `ai-cv-chat-app.md`, and the files sit in `backend/resources/media/`:

```yaml
- id: workchat-demo            # what the model writes; unique across the CV
  file: workchat-demo.mp4      # avif, gif, jpg, png, webp, mp4 or webm
  poster: workchat-demo.webp   # required for a video: shown until it plays
  seconds: 24                  # optional
  title: Short demo
  description: From typing a question to reading the answer
  alt: ...                     # optional; the description stands in
  question: How does … ?       # optional; offered in the viewer, 80 at most
```

**Beside the record, not in its frontmatter.** They were in the frontmatter
first, and every byte of a record is CV text: full context hands the file to
the model whole, and retrieval matches on it. The media's titles, alt text and
file names became part of the CV, and the made-up owner in the chat's own
pictures (below) was being read as the real one. Removing the block as the CV
is read was the other way, and was passed over: the CV would no longer be the
file as written, which is what `scan` promises. Only `*.md` is scanned, so a
`.media.yaml` cannot reach the CV, and the model is told of the media in a
list of their own. A media file with no record beside it is left out.

**The question is written with the picture**, by whoever chose it, and not
asked of the model. The model cannot see the picture, so a question it
suggested could be about something the picture is not of, and asking it for one
would cost a call on every reply that shows media. Whoever put the picture
there knows what it is evidence of. An item without one offers no question; a
generic "Tell me more about …" was tried and dropped, as it handed the model a
title to guess the subject from.

**Items on one topic can be a collection**, which a reply shows as one row
however many it holds:

```yaml
- collection: workchat-in-use  # an id like an item's, from the same pool
  title: Workchat in use
  description: On a phone and on a laptop, and a short demo
  question: How does … ?       # optional; for any item without its own
  items:                       # two at least; items as above, no collections
    - id: workchat-phone
      ...
```

Without collections the model can show three items, so a CV with twenty would
have it pick three almost at random, and a visitor would never learn the rest
were there. A collection is one of the three and opens on all of its items.
The model is shown each collection with its items under it, so it can still
show one item alone when that one is the answer. Collections are written
rather than one per record, since a record can hold two topics and a group
nobody named has no title or question. A collection with any item wrong is left
out whole: its count and its title would describe something the visitor does
not get.

**The chat's own pictures show a made-up owner.** Juniper Moss, the buoys and
the figures are invented, on a sample portfolio set up as mringdal.com sets up
the element (`header="none"`, `frame="page"`, `scrollbar="none"`, the same
parts and ring), and fed scripted replies. The palette is the light one from
professionalprofiler, a fork of this chat, and the page around it is plain and
flat, so the pictures look like neither site and nothing on them competes with
the chat. Their descriptions say the portfolio is made up, so the model does
not present it as the owner's. A band across each saying it was AI-generated
was tried and dropped: the made-up names say it already, and the band drew the
eye from the chat. Captures of the
live chat were tried first: they showed the owner's real code and GitHub
figures, which go stale as the repositories move, and a screenshot is not the
place to publish them.

`services/media` reads them once at startup. The model is given a list of ids,
titles and descriptions after the CV and before the date, whichever knowledge
mode is on, and shows some by writing a fence of language `media` with an id a
line. The browser looks the ids up in `GET /media` and draws them.

**Ids and not addresses**, because the model writes them. An id it made up is
passed over; an address it made up would be a broken picture, or somebody
else's. For the same reason an image in a reply's markdown is drawn as a link
and never loaded: fetching it would tell that site about the visitor.

**Only listed files are served.** `/media/{name}` looks the name up among the
entries and never joins it onto a path, so `contact.md` and the system prompt,
one directory up, have no address. SVG is not accepted: opened by itself it can
run script on the API's origin. There is no token on either route — an `<img>`
cannot send one, and this repository is public. Do not list anything that is
not yours to publish, and strip the location from photographs.

An entry that is wrong is logged and left out rather than stopping the server,
unlike an empty CV; `tests/test_media.py` fails on one, so CI sees it first.
Addresses carry a hash of the file and are cached for a year. The hash is taken
at startup, so replacing a file needs a restart; in development, saving any
record does it.

Files live in git, so keep them small: a picture under 300 KB, a video under
10 MB, silent, H.264 with `-movflags +faststart` so it starts before it has all
arrived. Anything longer belongs on a video site, with a link in the record.

### Configuration

`Settings` is a frozen dataclass built by `get_settings()`, cached for the
process. Nothing reads the environment at import: `require_env` raising is what
a missing secret looks like, and it should happen where a server is being
started rather than where a module is being imported.

Repositories and the chat turn do not call `get_settings()`. The providers in
`app/repositories/sql/__init__.py` and the chat route take `Settings` by
`Depends` and hand each piece down as a plain value: the token store gets its
notification throttle, the session store its rotation grace window, and
`answer()` gives `run_turn` a `ChatModel` and the system prompt. A store method
reading global configuration would depend on whatever the environment said, and
a test could change a window only by changing the environment;
`dependency_overrides[get_settings]` reaches all of them at once.

Values that consult no environment stay module constants in `app/common/config.py`,
because they are facts about the application rather than settings — the signing
algorithm, the tool-round cap, the cookie path. `REFRESH_COOKIE_NAME` is there
too for a different reason: `/v2/auth/refresh` declares it as a `Cookie` alias,
and FastAPI builds a route's parameter model when the route is declared, so the
name has to exist at import or not at all.

## Layering

| layer | may raise | knows about HTTP |
|---|---|---|
| `app/routes/` | `HTTPException` | yes — this is the boundary |
| `app/services/` | domain errors from `app/common/exceptions.py` | no |
| `app/repositories/` | domain errors | no |
| `app/common/` | domain errors | no |

Services staying HTTP-free is what lets them be tested, and reused, without a
request in flight.

`app/repositories/` is persistence as its own layer, and the only layer allowed
to know what the storage engine is.

A repository speaks in the domain models from `app/common/models/`, never the
ORM rows in `app/common/schemas.py`, and takes no session in its abstract
methods — so a service that depends on `UserRepository` can be exercised
against an in-memory implementation with no database in the process.

```
app/repositories/
├── base.py       the contract: UserRepository, TokenRepository,
│                 RefreshSessionRepository, TranscriptRepository,
│                 ConversationRepository
├── sql/          the SQLAlchemy backend — the only package naming a session
│   ├── __init__.py    its providers, and the package's front door
│   ├── _shared.py     private: result and column helpers
│   ├── user.py        one module per aggregate, named for the table
│   ├── token.py       it owns rather than the class inside it
│   ├── refresh_session.py
│   ├── transcript.py  the write half of the chat tables
│   └── conversation.py  and the read half
└── __init__.py   the composition root: binds a backend, exports the providers
```

The abstraction takes the plain name and the implementation is qualified —
`TokenRepository` is what a caller annotates, `SQLTokenRepository` is one way of
being one. `RefreshSessionRepository` is spelled out because `session` already
means a SQLAlchemy `AsyncSession` in these files, and the two appear together.

`transcript` and `conversation` cover the same two tables on purpose. They are
split by session ownership, not by data: the recorders have to outlive the
request that started them, the admin reads run inside one, and a single
abstraction claiming both would have to lie about that somewhere.

**There is deliberately no `commit` anywhere in `base`, and no unit of work.**
SQLAlchemy's `Session` is already a unit of work, so wrapping it in another one
would only add a verb other stores cannot honour: a file-write backend has no
rollback in any meaningful sense, and Mongo without a replica set has no
multi-document transaction and is already durable on an acknowledged write.
Either would have to stub a `commit` whose name implies a guarantee it cannot
keep.

Instead, repositories flush and `get_db` commits when the request ends cleanly,
rolling back when it does not. A service writes through repositories and says
nothing about durability. SQL still gets one transaction per request — FastAPI
caches `Depends(get_db)`, so every repository in a request shares a session —
but as a property of that backend, never something a service claims.

`get_user_repository` and `get_token_repository` are FastAPI dependencies whose
*own* dependencies are whatever the chosen backend declares. The SQL providers
ask for `Depends(get_db)`; a backend needing something else, or nothing, says so
there, and the route asking for a repository is unaffected either way. That is
what makes another store a new package plus a one-line change in `__init__.py`,
rather than an edit to every route and service.

### When the transaction actually ends

Nothing in a service commits, which is worth tracing once because the answer is
spread across three files. Issuing a token is the example: `issue_token`
(`app/services/admin.py`) writes a user and a grant and never mentions
durability.

```
route  Depends(get_user_repository)  ─┐
       Depends(get_token_repository) ─┤  both providers declare
                                      └─ Depends(get_db)   ← resolved ONCE
                                           └─ transaction(async_session)
                                                yield  → the request runs
                                                else:  → session.commit()
                                                except:→ session.rollback()
```

FastAPI caches a dependency for the life of a request, so `get_db` resolves once
and every repository is handed the *same* `AsyncSession`, and therefore the same
transaction. `users.add` and `tokens.add` only `flush()` — which is what assigns
`user.id` so the grant can reference it — and the commit fires when the request's
exit stack unwinds, in `transaction` (`app/common/db.py`). If the grant insert
fails, the user insert rolls back with it, because it was never a separate
transaction.

Two consequences that are easy to rediscover the hard way:

- **A streaming response still commits.** A dependency with `yield` registers on
  the request's exit stack, not the handler's, and the response is sent inside
  that stack — so for `/chat/stream` the session outlives the streamed body.
- **The transcript recorder cannot use any of this**, which is what
  `get_session_factory` is for. On client abort it runs *after* the request
  session is closed, so it opens its own scope; writing through the request's
  would be a use-after-close.

Where an operation is genuinely transactional on its own — `rotate` inserts a
successor and conditionally revokes its predecessor, so a lost race leaves no
orphan — the atomicity is internal to one repository method, which owns it
privately with whatever its backend has. Nothing needs two repositories to
share a transaction beyond the shared-session property above.

### What a request costs

Counted, not estimated — `SQL_ECHO=1` and the correlation id that every log line
already carries. Connection setup is excluded; these are steady-state figures.

| path | statements | commits |
|---|---|---|
| `POST /chat/stream` — v2, continuing a conversation | 7 | 3 |
| `POST /chat/stream` — v1, continuing a conversation | 6 | 3 |
| `POST /chat/stream` — first message of a conversation | +1 | 3 |
| `POST /v2/auth/refresh` | 5 | 1 |
| `POST /v2/auth/claim` | 3 | 2 |
| `GET /session` — v2 | 2 | 1 |

A v2 chat message is one session read, one atomic spend, and five transcript
statements. **Only the first is a question a token claim could answer** — the
transcript is the product, not authentication, and no token design removes it.

This comes up because a JWT is supposed to avoid lookups, and at a glance the
backend seems to do a lot of them anyway. The short answer is that the lookups
which remain are state a token cannot hold: how many questions are left, whether
this conversation belongs to you, what was asked.

**The spend does four checks for free.** `consume_query` puts
`revoked_at IS NULL`, `expires_at > now`, `used_queries < max_queries` and
`version = expected` into the predicate of the `UPDATE … RETURNING` it had to
run anyway. The obvious implementation — read the grant, check in Python, write
— is three statements and a lost-update race. Revocation, expiry, quota and
version therefore cost nothing extra.

**The claims earn their place.** `ver` separates v1 from v2 with no lookup;
`typ` rejects the wrong kind of token before any query; `tid` carries the grant
id so nothing has to search for it; and a refresh token's `jti` *is* its row id,
so rotation is a primary-key update rather than a lookup by token hash. The one
piece of vestige is `max_queries`, minted into v1 tokens and never read — the
quota always comes from the grant row.

**The session read is the only discretionary call**, and it buys less than it
looks. Grant revocation is already caught by the spend, so `_require_live_session`
only makes a *session*-level cut — the kind replay detection triggers — take
effect immediately rather than within the access token's remaining ≤15 minutes.
It stays: it is a primary-key read on a path where the same request spends one
to six OpenAI round trips at roughly a second each.

**Three transactions is not an accident.** The spend commits before the answer
streams, or an aborted stream hands back free questions. The question commits
before the model runs, or a crashed turn loses what was asked. The reply cannot
commit before the stream ends, because that is when it exists.

**A retry costs nothing, and the question is why that is safe.** Every question
carries an `X-Idempotency-Key` the client chose for it, and the spend and the key
commit together. Sending the key again skips the spend, which is what makes a
dropped connection recoverable: the hirer has paid, and got nothing. Three things
stop that being a way to ask for free. The server hashes the message itself and
refuses the key with any other question, so a key buys one question and never a
new one. A question runs at most `MAX_QUESTION_ATTEMPTS` times, so hanging up
repeatedly only buys the same answer a limited number of times. And the header is
required, because a request without one could not be retried.

A retry runs the model again rather than replaying a stored reply. A client that
hung up never saw a finished answer, so there is usually nothing to replay, and
keeping replies for this would be more text to retain and scrub. It also skips
storing the question when the first attempt already did, which is why the key
remembers the conversation: a first turn that failed left the client no id to
send back, and it would otherwise open a second one.

**`refresh` reads `refresh_tokens` twice.** The caller loads the session to check
its hash, and `rotate` loads it again to check it exists. That is
`RefreshSessionRepository.rotate` declining to trust that its caller checked —
the contract says it owns the race — and it costs one primary-key read per
rotation, which is once per access-token lifetime per client.

## Where to read next

- **Token flow** — the v1/v2 split, claim and refresh, quota: the
  [Token flow](../README.md#token-flow) section of the README.
- **Schema and retention** — [`database.md`](database.md).
- **Deploying, rate limits, backups** — [`deployment.md`](deployment.md).
