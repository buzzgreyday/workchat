---
title: AI CV Chat Application
type: project
tags: [python, fastapi, typescript, nextjs, react, postgresql, sqlalchemy, alembic, docker, full-stack, full-stack-developer, backend, frontend, rest-api, jwt, openai, tailwind, tool-calling, mcp, model-context-protocol, llm, cag, cache-augmented-generation, rag, retrieval-augmented-generation, prompt-caching, long-context, software-engineer, security, authentication, sse, server-sent-events, streaming, async, concurrency, bash, shell-scripting, caching, idempotency, software-architecture, api-contracts, web-components, privacy, testing, evals, mypy, ci-cd, github-actions, transactions]
dates: "2026-"
summary: "This chat application itself — a full-stack AI-powered CV assistant (FastAPI/PostgreSQL backend, Next.js/TypeScript frontend, Dockerized) that lets hiring managers query Michael's CV through an LLM that holds the whole CV in context (cache-augmented generation, with retrieval as a switchable alternative) instead of a static resume. BUILT BY MICHAEL: his own project, not a third-party product - the tool the hirer is using is itself one of his work samples. LIVE: deployed and serving this conversation."
media:
  - collection: workchat-in-use
    title: Workchat in use
    description: On a phone and on a laptop, a collection of pictures, and a short demo, all AI-generated examples on a made-up portfolio, the chat set up as on the website but in a light palette
    question: How does the chat fit both a phone and a laptop?
    items:
      - id: workchat-phone
        file: workchat-phone.webp
        title: On a phone
        description: A question answered with code, in a frame of its own
        question: How does the chat show code from GitHub?
        alt: "An AI-generated example of the chat on a phone, on a made-up portfolio for a Juniper Moss: Python from a fictional repository that drops a buoy reading too warm to be the sea"
      - id: workchat-laptop
        file: workchat-laptop.webp
        title: On a laptop
        description: Figures answered as a table, in the chat's corner window
        question: Where do the chat's GitHub figures come from?
        alt: "An AI-generated example of the chat as a corner window on a made-up portfolio: a fictional engineer's top five languages, answered with a ranked table of made-up shares"
      - id: workchat-collection
        file: workchat-collection.webp
        title: A collection in a reply
        description: Pictures on one topic, shown as one row that opens on all of them
        question: How does the chat show several pictures on one topic?
        alt: "An AI-generated example of a reply on a phone: three made-up pictures of a buoy network, stacked as one row with the count 3 pictures"
      - id: workchat-viewer
        file: workchat-viewer.webp
        title: Full screen
        description: A collection opened, with the question written for that picture
        question: Where do the questions under a picture come from?
        alt: "An AI-generated example of the full-screen viewer: the second of three made-up pictures, a week of water temperature, with a question to ask under it"
      - id: workchat-demo
        file: workchat-demo.mp4
        poster: workchat-demo.webp
        seconds: 13
        title: Short demo
        description: From typing a question to reading the answer, an AI-generated example on the made-up portfolio, without sound
        question: What happens between asking a question and the answer?
  - id: workchat-architecture
    file: workchat-architecture.webp
    title: How it fits together
    description: The chat, the backend, and what the backend talks to
    question: What does the backend talk to, and why?
    alt: "The chat calls the FastAPI backend, which reads the CV records and calls the language model, GitHub and PostgreSQL"
---

## Technologies
Backend: Python, FastAPI, SQLAlchemy (async), Alembic migrations, PostgreSQL, JWT-based access tokens, OpenAI tool-calling, tools served over MCP (Model Context Protocol), retrieval-augmented or cache-augmented generation over the CV, switched in configuration.
Frontend: Next.js, React, TypeScript, plain CSS (built with Tailwind CSS until October 2026).
Infrastructure: Docker Compose, Caddy reverse proxy with automatic HTTPS.

## What it does
- The chat interface a hiring manager is using right now: questions are answered by an LLM agent that has every one of these CV records in its prompt from the start, rather than a static PDF resume — or, in its retrieval mode, searches them with tools (search_entry_index, read_entry_full). It can also read Michael's public GitHub repositories, to show the code and commit history behind something the CV describes, and answer with statistics about his public GitHub activity: languages, repositories and contributions.
- Backend: FastAPI serving a streaming chat endpoint, async PostgreSQL access via SQLAlchemy, Alembic-managed schema migrations, and per-hirer JWT access tokens scoped by expiry and query count.
- Frontend: Next.js/TypeScript chat UI with streamed responses, styled in plain CSS. Code and tables in a reply get a view of their own, with syntax colouring, copy and line wrapping, the same on a phone and in the embedded element. Where a CV record has pictures or short videos, the chat can show them in its answer, one at a time or a topic's collection as one row, and each opens full screen. It began on Tailwind CSS and moved off it in October 2026, to keep button and effect work in readable stylesheets.
- Guest trial: a visitor without a link can be offered a few questions, earned with an invisible proof-of-work in the browser and limited to one trial per IP address per day. Addresses are never stored, only a keyed hash that is deleted when its day ends.
- Infrastructure: containerized with Docker Compose; Caddy handles TLS and reverse proxying in production.

## Engineering details
- **Security.** Per-hirer JWT access tokens, scoped by both expiry and a query
  count, with tokens stored hashed rather than in plain text. The system prompt
  is added server-side only and stripped from both the JSON and streaming
  responses, so it never reaches the client; a `system` message arriving in a
  request is dropped rather than forwarded to the model. Tool-call rounds are
  bounded so a misbehaving model cannot loop indefinitely. GitHub access is
  read-only and held to the owner's public repositories on the server's side
  too: arguments that could reach another account, and search syntax that
  could widen a query, are refused before a call leaves the backend.
- **Streaming.** Replies arrive token by token over server-sent events (SSE),
  parsed incrementally on the client and rendered as they land.
- **Asynchronous throughout.** Async FastAPI handlers, async SQLAlchemy against
  PostgreSQL, and async file access, so streaming a long reply does not block
  other requests. Concurrency is the normal case here, not an afterthought.
- **Shell scripting.** Bash underpins the operational side: the container
  entrypoint that applies Alembic migrations on start, and the backup scripts
  that dump the database and pull the private resources off the server.
- **Tools over MCP.** Every tool the model can call comes from an MCP
  (Model Context Protocol) server: the CV's own search, in-process, when
  retrieval is switched on, and GitHub's hosted server, connected read-only
  and limited to Michael's repositories.
  A second in-process server, switched on or off in configuration, counts up
  GitHub statistics — repositories, language shares, a year's contributions —
  so the model reports figures instead of adding up lists itself, and it
  leaves private activity out. The chat layer depends on a small tool
  interface, not on MCP or the servers behind it, and tool calls in one round
  run concurrently. Which servers run, and every limit on them, is
  configuration rather than code: one file, checked when the server starts.
- **Two ways to know the CV.** By default the model has the whole CV in
  context (cache-augmented generation): every record goes into the system
  prompt, built once at startup in a fixed order so the provider's prompt
  cache keeps it, on gpt-6-luna, a cheap long-context model. One setting
  switches it to retrieval instead (retrieval-augmented generation), where the
  model searches the CV with tools and reads the records it opens. Michael
  chose the default by measurement: on the chat's own evaluation questions,
  three runs each, full context made no real mistakes, answered in about a
  second against five for retrieval on the previous model, and cost about a
  twelfth as much — one model call per question instead of three, with the
  long prompt served from the cache. Each mode is its own package behind one
  small interface, and the rest of the chat never learns which one is running.
- **Bounded cost.** Tool output is resent to the model on every later call, so
  it has a budget: past it, the oldest results are swapped for a one-line note
  and fetched again only if needed. The budget is set per kind of visitor —
  tighter for an anonymous guest trial than for a hiring manager with a link —
  and every tool call has a size cap and a time limit.
- **Caching.** The CV is read once at startup — as the prompt section in
  full-context mode, or as the search index in retrieval — and shared across
  every conversation rather than re-read per request. The prompt is laid out
  for the provider's prompt cache: the system prompt and the CV never change
  between calls and come first, and the date, which changes daily, comes last,
  so nearly every call is served the fourteen-thousand-token prefix from cache
  at a tenth of the price.
- **Idempotent retries.** Every question carries an idempotency key, and the
  server also hashes the message, so a dropped connection can be retried
  without spending a second question, and a key can never buy a different one.
  Two sends in the same instant ask once.
- **Atomic spending.** One conditional `UPDATE` checks that the token is not
  revoked or expired and still has questions left, and spends one, so
  concurrent requests cannot overspend. Each request runs in a single
  transaction that commits or rolls back as a whole.
- **Tamper-proof history.** The server signs the conversation history it
  returns and accepts only history it signed, so a client cannot pad or
  rewrite the context sent to the model.
- **Abuse protection with privacy by design.** Guests earn a trial with an
  invisible proof-of-work, limited per IP address and per day. Addresses are
  never stored, only a keyed hash under a key that changes daily, and
  scheduled purges delete what is no longer needed.
- **Clean layering.** The chat turn is a pipeline of generators: the model loop
  knows nothing of SSE, and the route knows nothing of OpenAI. Auth is a
  FastAPI dependency rather than middleware, so each endpoint gets the check
  it needs, and tests can swap it in one place.
- **Progress without leaking.** While a reply is pending, the stream sends
  fixed status codes ("thinking", "reading the code on GitHub"), which the
  frontend turns into words. What the model looked up never reaches the
  browser.
- **Embeddable by contract.** The frontend also ships as a `<workchat-chat>` web
  component that mringdal.com loads at runtime. Its attributes, event, custom
  state (on while it works, for the host to style), shadow parts and CSS
  variables are a documented public API, and a contract test runs the website's
  own end-to-end suite against the freshly built component to catch drift.
- **Measured quality.** An eval suite drives the live chat with real questions
  and measures how often it wrongly denies something the CV contains, so a
  prompt or model change is judged by a number. Every model call logs its
  prompt, cached and completion tokens, so speed and cost are measured beside
  accuracy — which is how the full-context default was chosen over retrieval.
- **Checked in CI.** Typed Python (mypy), tests, a check that the database
  schema matches its migrations, and a production deploy that waits for
  approval.

For the wider stack this sits in, see "Frameworks and Tools".

## Authorship
Michael built this application. It is one of his projects, not a third-party
product, a hosted service, or a template he filled in — he designed and wrote
it end to end, from the database schema through the frontend to the deployment
that is serving this conversation. If a hiring manager asks who made this chat
bot, the answer is Michael, and the thing they are using is itself a work
sample.

## Status
Live. This is the application serving this conversation — deployed and publicly reachable.

## Note
Designed and built end-to-end — backend API, database schema, frontend, and deployment setup — as a self-contained full-stack project, distinct from his day-to-day backend-focused work at iEDI.