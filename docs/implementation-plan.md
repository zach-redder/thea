# Implementation plan

**Audience: future Claude (or human) sessions that will build THEA.** Read this
before writing code. It turns [vision.md](vision.md) into ordered, testable
work. Update it as you go. It's a living document, and the checkboxes are the
project's memory of what's done.

## What we're building

THEA is **JARVIS**: an AI that talks with Zach, knows him, and gets things done.
She is an agent first. The context layer (memory, profile, reasons, history)
is her foundation, the thing that makes her *his*, but it is not the product.
Every phase should make her feel more like someone you talk to and less like a
database with a chat box.

When choosing between two designs, use these bars to decide:

| Bar | What it means | Target |
|---|---|---|
| **Responsive** | She answers fast and talks naturally | Tier 0 < 300 ms; first spoken audio < 1.5 s; typed first token < 1 s |
| **Knows you** | She uses the right fact at the right moment, unprompted, and never recites a dossier | Memory evals pass; no "as you told me" boilerplate |
| **Capable** | She does real things across your accounts, house and devices | Every phase adds at least one new thing she can *do* or *perceive* |
| **Trustworthy** | She asks before anything that matters, says when she's guessing, and never leaks | Policy layer in code; approvals show the exact action |
| **Herself** | A consistent personality with opinions and humor, not an assistant voice | Persona evals; she sounds the same on every surface |
| **Alive** | She has an ongoing inner life: she notices things, thinks between conversations, and speaks up on her own when it's worth it | She starts conversations Zach is glad she started; "not now" feedback trends down over time |

A strong context layer is how she meets "knows you." It is never a reason to
delay "responsive" or "capable." See
[ADR 00xx: agent first, context as foundation](decisions/).

## Session protocol

Do this at the start of every session:

1. Read [AGENTS.md](../AGENTS.md) (rules, invariants), then
   [vision.md](vision.md), then this file.
2. Find the **first phase with unchecked tasks**. Work there. Don't skip
   ahead: later phases assume earlier ones. If you must, say why in the
   phase's *Notes*.
3. Read the design doc each phase links to *before* coding it.
4. **Spec before code, tests before implementation** (red → green →
   refactor). Every task below lists its acceptance test.
5. Run `just lint` and `just test` (and the web build for `apps/web` changes)
   before calling anything done. See [development.md](development.md).
6. Tick the boxes you completed, add anything you discovered under *Notes*, and
   if you made a decision a future reader would question, write an ADR in
   `docs/decisions/`.
7. Don't commit personal data, and don't hand-edit generated files
   (`migrations/`, `models/`). Schema changes go through `THEA DB.xlsx` and
   `just gen-schema` ([data-model.md](data-model.md)).
8. Keep a phase **shippable**: at the end of it, THEA does something new that
   Zach can use. Prefer a thin vertical slice over broad scaffolding.
9. **If a task is blocked on Zach** (workbook edits, secrets, hardware), do
   the unblocked tasks in the same phase against fixtures and wire them to
   the real thing when it lands. Note the blocker under *Notes*.

### Things that need Zach (don't guess; ask)

- Real secrets (API keys, OAuth client secrets), never invent or commit them.
- Editing `THEA DB.xlsx` (it holds personal data and lives outside the repo).
  Prepare the registry rows as text in the PR/notes, and ask him to paste
  them, or edit it only when he's explicitly said to.
- Editing the core context files in `context/` (they hold personal data and
  live outside the repo, like the workbook).
- Anything in [vision.md → Open questions](vision.md#open-questions).
- Hardware purchases and physical setup (mics, cameras, hubs).
- Any action on his real accounts (posting, sending, spending, unlocking).

## Status

| Phase | Name | State |
|---|---|---|
| 0 | Foundation | ✅ done |
| 1 | She talks (text, persona, sessions) | ✅ done |
| 2 | She remembers | ✅ done |
| 3 | She can do things (tools, approvals, calendar, GitHub) | ✅ done |
| 4 | She's on your phone and you can see your life (dashboard, stats, habits) | ✅ done |
| 5 | She speaks and hears (ElevenLabs, STT, wake word) | ✅ in the app and one room; more rooms need hardware |
| 6 | She runs the house | ✅ software; waits for a hub ([hardware.md](hardware.md)) |
| 7 | She's on your desktop | ✅ done |
| 8 | She's aware and proactive (ambient, addressee detection, vision) | ⬜ |
| 9 | More accounts, production hardening | ⬜ |

## Starting values and conventions to reuse

- **Models** (verify current IDs with the `claude-api` skill before
  hard-coding; they're data in `thea.config`): `default_model` Sonnet-class,
  `fast_model` Haiku-class, deep work Opus-class. Embeddings: Voyage voyage-4, 1024-d (ADR 0012).
- **Reuse what exists:**
  `thea_agent.core.config.Settings` (secrets only), `core.security.require_token`,
  `channels.base.Channel`, `tools.registry.ToolRegistry`,
  `api.v1.schemas`, `thea_contracts` messages, `thea_db.db`
  (`make_engine`, `make_session_factory`, `transaction`), and the
  `_not_implemented` helper in `api/v1/` (remove it from a route when you
  implement it).
- **Test style:** FastAPI `TestClient` + `dependency_overrides` (see
  `services/agent/tests/test_api.py`). For DB tests use a real Postgres
  (pgvector image, via `testcontainers` or the compose `postgres`), not mocks.
  Mock only the network edges (Anthropic, Voyage, ElevenLabs, providers).
- **Where new code goes:** [AGENTS.md → Where things go](../AGENTS.md#where-things-go).

## Dev environment: tests must not depend on Docker Desktop

Docker Desktop does not work reliably on Zach's Windows PC. Docker stays the
deployment approach, but **local development and tests must work without
Docker Desktop.** Rules for every session:

1. **Fixtures check env vars first.** DB and Redis test fixtures use
   `TEST_DATABASE_URL` / `TEST_REDIS_URL` when set and fall back to
   `testcontainers` only when they aren't. Never write a test that can only
   run with a Docker daemon.
2. **Supported local setups, in order of preference** (document all three in
   [development.md](development.md)):
   - **WSL2 + Docker Engine (no Desktop):** Ubuntu in WSL2, Docker Engine
     installed with `apt`, repo cloned inside the Linux filesystem
     (`~/thea`, never `/mnt/c/...`), VS Code via the WSL extension. Compose
     and testcontainers work as normal.
   - **Native services:** Postgres with pgvector and Redis installed directly
     (in WSL2 or on the machine); set the two env vars; `just test` runs
     against them.
   - **Remote on the home server:** once it exists (decision 2), develop over
     VS Code Remote-SSH with Docker running on the server.
3. **CI is the source of truth.** GitHub Actions runs the full suite with
   Postgres (pgvector image) and Redis as service containers on every push.
   If a test passes locally but fails in CI, CI wins.
4. **`just` recipes detect the environment:** `just test` uses the env vars
   if set, else Docker if a daemon is reachable, else fails with a message
   pointing to development.md (not a stack trace).
5. If a session is running somewhere without Docker or the services, it
   still runs the unit tests that don't need them (`pytest -m "not db"`)
   and says clearly in its notes which tests it could not run.

---

## Phase 0: Foundation ✅

Done: monorepo, workspaces, CI, Docker, schema generated from the workbook,
service skeletons with health + auth, the web shell and the docs. See
[architecture.md](architecture.md).

---

## Phase 1: She talks

**Goal:** In the web app, Zach has a real conversation with THEA. She sounds
like a person ([persona.md](persona.md)), uses what she knows about him, and
the conversation survives a refresh and moves between devices.

**Prereqs:** `THEA DB.xlsx` seeded locally (`just db`, `just seed`, load the
seed); `ANTHROPIC_API_KEY` and `THEA_API_TOKEN` in `.env`.

### Tasks

**1a. Schema first** (needs Zach to edit the workbook, see
[data-model.md](data-model.md#planned-schema-additions))
- [x] Move `thea.memories` into the workbook registry; delete the generator
  fallback.
- [x] Add `thea.conversations`, `thea.messages`, `thea.tool_calls`.
- [x] `just gen-schema`; review the diff; apply migrations (`just db`).
- *Accept:* `just check-schema` clean; tables exist in Postgres.
- *If blocked:* do 1c–1d against fixtures (see session protocol step 9).

**1a′. Test setup without Docker Desktop** (do this first; see
[Dev environment](#dev-environment-tests-must-not-depend-on-docker-desktop))
- [ ] DB and Redis fixtures read `TEST_DATABASE_URL` / `TEST_REDIS_URL`, with
  `testcontainers` as the fallback; mark DB/Redis tests with `db` / `redis`.
- [ ] `just test` environment detection with a helpful failure message.
- [ ] CI workflow runs the full suite with Postgres (pgvector) and Redis
  service containers.
- [ ] [development.md](development.md): the WSL2 + Docker Engine, native
  services and remote-server setups, step by step.
- *Accept:* the full suite passes in CI; on a machine with only native
  Postgres and Redis and the env vars set, `just test` passes with no Docker
  installed.

**1b. Data access**
- [x] `thea_db/repositories/config_repo.py`: `get_config()` (single row).
- [x] `prompts_repo.py`: `active_prompts(context)`.
- [x] `profile_context_repo.py`: `get_profile_block()` (profile, personality,
  context).
- [x] `conversation_repo.py` (new): create/append/list/get conversations and
  messages.
- [x] `session_store.py`: Redis working memory (keys and TTLs in
  [memory.md](memory.md#redis-working-memory)); session lookup by recency so
  sessions span channels.
- *Accept:* repository tests against a real Postgres/Redis.

**1c. The persona**
- [x] Write `runtime/prompts/core.md` from [persona.md](persona.md) (the
  versioned fallback); `prompt_loader.py` prefers an active `thea.prompts`
  row named `core`, else the file.
- [x] `context_builder.py`: assemble layers in cache order
  ([agent-runtime.md](agent-runtime.md#prompt-caching)); stable-prefix
  byte-identical across turns (test it).
- [x] Channel-style blocks (`web`, `phone`, `voice`, `desktop`).
- *Accept:* a snapshot test proving the prefix is identical turn to turn; a
  banned-phrase test over canned model outputs
  (`tests/persona/test_banned_phrases.py`).

**1d. The model**
- [x] `llm/claude_client.py`: async Anthropic client, prompt caching (cache
  breakpoint after the stable prefix), streaming, retries/timeouts, model
  from `thea.config`. The only Claude caller in the repo.
- [x] `runtime/loop.py`: single-turn loop without tools yet; strict role
  alternation; per-turn budget.
- [x] `runtime/intent_router.py`: tiers 1–2 only for now (tier 0 arrives with
  tools).
- [ ] Latency instrumentation from day one: stage timings per turn in
  structured logs (context build, time to first token, total).
- *Accept:* tests with the Anthropic client stubbed; one opt-in live test
  (`pytest -m live`, skipped without a key); typed first token < 1 s in the
  live test.

**1e. API + web**
- [x] Implement `POST /api/v1/chat` and `/chat/stream` (SSE),
  `POST /api/v1/sessions/list`, `GET /api/v1/session`.
- [x] Implement the WebSocket `/api/v1/ws` for streaming + session events
  (auth already done).
- [x] Web: streaming replies in `talk-panel.tsx`; **token pairing screen**
  (Settings → paste `THEA_API_TOKEN`; `apiToken.set`); load history on
  refresh; Logs page lists sessions.
- [ ] Feedback on every reply: thumbs up/down and "that's wrong", stored
  against the turn (becomes eval data in Phase 4).
- *Accept:* typed chat works end to end; refresh keeps history; a second
  browser/device continues the same session; `/health/detailed` reports real
  Postgres/Redis status.

**1f. Persona evaluation**
- [x] `tests/persona/` golden conversations with an LLM-judged rubric (opt-in,
  `-m live`): no boilerplate, brevity, uses a known fact, no lists in
  `voice` channel.

**Definition of done:** Zach chats with her in the browser; she's warm, brief
and has a point of view; she uses something from his context naturally;
history persists.

**Notes / risks:** Prompt-cache breakage is the silent cost bug. Keep the
prefix test. Don't add retrieval yet; it's Phase 4.

---

## Phase 2: She speaks

**Goal:** She talks out loud in the web app and on the phone. This is the
cheapest big step toward JARVIS. [voice-pipeline.md](voice-pipeline.md),
[ADR 0005](decisions/0005-voice-stack.md).

### Tasks
- [ ] `services/voice/output/tts.py`: ElevenLabs streaming TTS; `voice` from
  `thea.config`; sentence-chunked streaming from the agent's token stream.
- [ ] `POST /api/v1/speak` implemented (auth exists) + `speak: true` in chat;
  web plays streamed audio (`<audio>`/MediaSource) so THEA speaks in the
  browser/phone.
- [ ] Persona for speech: write-for-the-ear rules enforced in the `voice`
  channel style; number/date normalization.
- [ ] Web: a "voice replies" toggle and the orb animates while she speaks.
- [ ] Latency: stage timings for TTS; a budget test against
  [voice-pipeline.md](voice-pipeline.md#latency-budget).
- *Accept:* she speaks replies in the web app with first audio < 1.5 s; spoken
  replies pass the no-lists persona check.

**Definition of done:** Zach types, she answers out loud, and it feels like
talking to someone.

**Notes:** Decision 1 (voice choice) is needed here.

---

## Phase 3: She's in your pocket

**Goal:** THEA runs on the home server and lives on the phone, including the
Action button. [remote-access.md](remote-access.md),
[infra/deploy/README.md](../infra/deploy/README.md).

### Tasks
- [ ] Deploy to the home server; Tailscale + `tailscale serve` HTTPS; fix
  CORS origins.
- [ ] PWA hardening: install flow, offline shell, **Web Push** (VAPID keys;
  service worker; subscribe endpoint) for approvals and reminders.
- [ ] Quiet hours: DND and sleep suppression for push, from `thea.config`.
- [ ] Phone context API: implement `POST /api/v1/phone/context` and
  `/phone/share` (contract `PhoneContext` exists).
- [ ] **"Talk to THEA" Shortcut:** Action button / lock screen → dictate →
  she replies out loud (uses Phase 2 TTS).
- [ ] **Quick capture Shortcut:** one press → dictate → saved as an idea or
  task with no conversation; confirmed with a short sound or haptic.
  `POST /api/v1/capture` (new) stores it and tags it for later.
- [ ] Document both Shortcuts and the automation pack in [api.md](api.md).
- *Accept:* installed on the phone via Tailscale; both Shortcuts work from the
  lock screen; a quick capture shows up in the web app within seconds; push
  respects quiet hours.

**Definition of done:** the "From the phone" scene works; Zach can talk to her
or capture an idea from the lock screen in one press.

**Notes:** Decision 2 (server hardware) is needed here. It's the most urgent
open decision after the workbook.

- *2026-12-23:* Docker can't run on the dev PC (WSL2 won't install), so local
  Postgres/Redis are native processes: `just services-up` (Postgres 16 +
  pgvector on **5433**, Garnet on 6379). See
  [ADR 0011](decisions/0011-native-dev-services.md). This changes the "Prereqs"
  line above: `just services-up` replaces `just db`.
- *2026-12-23:* Test infrastructure is done: root `conftest.py` provides
  `pg_url`, `db_engine`, `db_session` (rolled back per test) and
  `redis_client` (flushed per test) against a throwaway `thea_test` database.
  Mark such tests `integration`. `live` tests are opt-in (`pytest -m live`).
  CI runs the same tests against service containers. Testcontainers isn't used.

- *2026-12-23:* 1a code side done: migrations and models for `thea.memories`
  (now from the registry, with `status`, `superseded_by`, `last_recalled_at`),
  `thea.conversations`, `thea.messages` (plus cache-token columns) and
  `thea.tool_calls` were generated from a copy of the workbook with the new
  registry rows added (table ids 33-36). **Still needed from Zach:** paste
  `THEA DB - Phase 1 rows.xlsx` into `THEA DB.xlsx`, after which
  `just check-schema` must be clean. Runtime tables need registry rows only,
  no data tab. `just db-rebuild` recreates, seeds and verifies the local
  database against the workbook.
- *2026-12-23:* 1b done. The workbook has no `core` prompt; its global prompt
  (`system_base`) is treated as part of the situational layer, which always
  includes `context='global'` prompts. The shipped `core.md` stays the persona
  unless an active `core` row overrides it.

- *2026-12-23:* 1d done. Routing is deterministic (no classifier call):
  short voice turns without reasoning words go to `fast_model`, everything
  else to `default_model`. Continuity window = 2 h (`runtime/loop.py`).
  Prefix is ~1.5K tokens with today's data: it caches on Sonnet 4.6 (minimum
  1024) but not on Haiku 4.5 (minimum 4096); fine for cheap fast turns.
  (Models since replaced, see ADR 0023.)
  The live test (`pytest -m live`, ~1 cent) confirmed the cache hit.

- *2026-12-23:* 1e done and checked end to end against the real API: SSE
  streaming, a phone turn continuing the web conversation with no session id,
  history on refresh, 401 without a token, real `/health/detailed`. That run
  caught a cache bug: the channel-style block was inside the cached prefix, so
  every device switch rewrote the cache. It now sits after the breakpoint
  (persona.md already said the prompt is identical across channels); the
  re-run showed the phone turn reading all 1,432 prefix tokens from cache.
  Turn latency was 0.8-1.3 s. Web: pairing in Settings, streamed replies,
  history on load, Logs lists conversations.

- *2026-12-23:* 1f done: `tests/persona/test_golden.py` (`-m live`, one reply
  per case plus one judge call; synthetic profile). Its first run caught a real
  failure: asked about tomorrow's weather, she made up a forecast with numbers.
  `core.md` now says live facts (weather, news, prices, schedules) come only
  from tools or context, and she says so in one sentence without explaining
  her plumbing. All five cases pass. Re-run it when the persona prompt, the
  context builder or the model changes, not on every commit.

- *2026-12-23:* Latency. Our overhead per turn is ~5 ms; time to first token
  is the model's (Sonnet 4.6 0.7-1.3 s, Haiku 4.5 ~0.3 s). Short casual turns
  now route to the fast model on every channel, not just voice; follow-ups to
  long answers stay on the default model. The golden persona eval still
  passes. HTTP keep-alive (httpx drops idle connections after 5 s) was
  measured and made no meaningful difference (~30 ms), so it's unchanged.

---

## Phase 4: She knows you

**Goal:** Things Zach tells her stick, come back at the right moment, and stay
true over time. This is the context layer: curated, structured and tested,
serving the agent rather than replacing it. [memory.md](memory.md) is the
design.

### Tasks
- [x] Schema: `thea.memories` gets `status`, `superseded_by`,
  `last_recalled_at` (workbook).
- [x] `memory/writer.py`: Voyage embeddings (1024-d, ADR 0012), insert, dedupe by
  similarity threshold.
- [x] `memory/extraction.py`: fast-model pass → structured operations
  (`remember`, `update_fact`, `link`, `forget`) validated with Pydantic.
- [x] Trigger extraction on session idle (Redis TTL event or a scheduler
  sweep) and via `POST /api/v1/sessions/end`.
- [x] `memory_repo.py` + `memory/retrieval.py`: pgvector search, scoring
  (similarity × recency × salience + entity boost), entity-linked retrieval,
  top ≈ 6.
- [x] Wire retrieval into `context_builder.py` (below the cache breakpoint).
- [x] "Forget that" flow: explicit user command and the web browser delete.
- [x] `POST /api/v1/memories/list` (semantic search when `search` set); web
  Memory page becomes real (search, filter, delete, "why do you remember
  this?" provenance).
- [x] `scheduler/jobs/daily_synthesis.py`: nightly consolidation + rewrite of
  `identity.context`.
- [ ] `scheduler/jobs/stale_data_check.py`: flag old high-salience facts not
  recalled or confirmed recently; she occasionally asks "is this still
  true?" (rate-limited, never more than one per day).
- [ ] `scheduler/jobs/transcript_export.py`: each ended session is written as
  a markdown transcript plus a summary to `thea.config.transcript_dir`.

**4e. Seeing and sharing it**
- [ ] `POST /api/v1/memories/list` (semantic search when `search` set); web
  Memory page becomes real (search, filter, delete, "why do you remember
  this?" provenance, reason shown).
- [ ] **MCP context server** (`services/agent/mcp_server/`, read-only):
  tools `search_memories`, `get_profile`, `get_context_file`,
  `recent_captures`; token-authed over Tailscale only. Claude Code and other
  clients can read what THEA knows. Writes stay inside THEA.

**4f. Memory evals**
- [ ] `tests/memory/` golden set: told X → recalls X next session; corrected
  X → uses the new X; near-duplicates don't add rows; a guest/ambient turn
  writes nothing; irrelevant memories stay out of the prompt.
- [ ] **Context-growth eval:** run the golden set with 10×, then 100×,
  synthetic memories loaded; quality must not drop (context rot guard).
- [ ] Feedback from Phase 1 ("that's wrong") turned into eval cases weekly.
- *Accept:* tell her a fact in one session, she uses it in a new session next
  day (integration test with a fake clock); a correction supersedes the old
  fact; the context-growth eval passes; Claude Code can query her memory
  over MCP.

**Definition of done:** the "Mid-thought" and "Across surfaces" scenes in
[vision.md](vision.md#what-good-feels-like) work in text and voice; she knows
*why* Zach decided things, not just what he decided.

**Notes:** More context is not better. If an eval regresses as memory grows,
fix retrieval before adding anything else.

**Notes:**

- *2026-12-24:* Built and tested (synthetic data; the LLM and Voyage are
  faked in tests, so no credits spent). The acceptance test
  `test_a_fact_told_one_day_is_used_in_a_new_conversation_the_next_day` runs
  the real turn loop, closes the session on the idle sweep and recalls the
  fact in a new conversation on another channel the next day. Corrections
  supersede (writer tests), near-duplicates merge (per write at 0.90, nightly
  at 0.92), and privacy mode writes nothing.
- *2026-12-24:* Workbook updated directly at Zach's request (backup in
  `H:\codebases\THEA\backups\`): registry rows for `thea.memories`,
  `conversations` (now with `private`), `messages` and `tool_calls`; the 12
  embedding columns at `vector(1024)`; the four `wardrobe.accessories.specs`
  cells repaired to valid JSON (same keys and values). `just check-schema` is
  clean, and `just db-rebuild` now loads and verifies everything without
  `--skip-invalid-json`.
- The nightly `identity.context` rewrite is split by ownership. THEA refreshes
  only the living fields (`current_headspace`, `current_focus`,
  `current_challenges`, `energy_level`), only on nights with new memories,
  from the last 14 days of them. Zach's own fields (tone, life stage, living
  situation, humor, ...) are never sent to the model or written. Output is
  flattened and capped because it lands in the system prompt. Live check:
  `tests/memory/test_narrative_live.py` (one Haiku call) passed first time.
- No `core` prompt row on purpose: `runtime/prompts/core.md` is the persona
  that the golden tests run against, so a row would override it untested.
  Add one only to experiment.
- Differences from the plan: `/memories/list` search is a literal substring
  match. That's more predictable for a browser than semantic search, and
  semantic recall is what she uses herself. A spoken "forget that" takes
  effect when the conversation closes (extraction emits `forget`), not
  instantly; the web Forget is instant. Guests and ambient speech get handled
  with voice (Phase 5); for now privacy mode is the switch.
- Security review fixes: recalled memories are flattened, capped and fenced
  as data in the prompt. The extraction input is JSON lines. Operations can
  only touch memories shown to the model, at most five per conversation.
  Delete removes every earlier version. A conversation touched in privacy
  mode is never distilled: `thea.conversations.private` is set in the same
  transaction as the message, and checked again inside the write
  transaction.
- Live check (`tests/memory/test_extraction_live.py`, `-m live`, one Haiku
  call). The first run failed: with one flat shape for every operation,
  Haiku mixed fields between operations and got "Saturday" wrong by a day.
  The model now returns one list per operation (`remember`, `corrections`,
  `forget`, `links`) with required fields, and the input lists the coming
  week's dates one per line. It now gets the correction, the entity link and
  the date right. Repeated extraction failures stop after 3 attempts (the
  conversation closes without memories), so a permanent error can't call the
  API every 5 minutes.
- Web: first screen in the blue direction. Tokens moved from ember to
  arc/glint blue, soft synthesized interface sounds with a Settings switch,
  and Memory as a timeline whose node size and glow show salience, with
  provenance links into Logs.

---

## Phase 5: She does things

**Goal:** Tools, with real trust controls, plus the first integrations
(calendar, GitHub) and the morning brief. [integrations.md](integrations.md)
is the design.

### Tasks
- [x] Credential store: `thea.integration_credentials` (workbook), encryption
  helper, [ADR 0009](decisions/0009-integration-credentials.md).
  *`integrations/credentials.py` (Fernet); key generated into `.env`.*
- [x] `tools/registry.py`: load `thea.tools` ⨝ `thea.integrations`; honor
  `enabled`, `requires_confirm`; stable tool list per session.
  *Rows are group switches; code defines the tools and decides confirmation
  ([ADR 0013](decisions/0013-tool-loop-and-approvals.md)).*
- [x] Tool loop in `runtime/loop.py`: tool use, iteration cap, deadline,
  `POST /api/v1/stop`.
- [x] **Approvals:** pending approval in Redis → pushed on the WebSocket →
  `POST /api/v1/approvals/resolve`; timeout = deny. Web UI approval cards.
  *Also on SSE; `GET /approvals/pending` restores cards after a reload.*
- [ ] `tools/mcp.py`: connect MCP servers from `thea.integrations` rows
  (Google Calendar, Notion first).
  *Not needed so far: every account has a native connector.*
- [ ] `integrations/base.py` `Integration` ABC (exists as skeleton) +
  `integrations/google_calendar.py` and `integrations/github.py` (read first;
  webhook receiver for GitHub).
  *GitHub and Google Calendar built and tested against mocks (sign-in from
  Settings, read, create with approval). Left: real accounts, and the GitHub
  webhook, which needs an address GitHub can reach; until then it checks every
  15 minutes.*
- [x] Connectors, all tested against mocks: Gmail with package tracking, Drive,
  Contacts, YouTube, Outlook, Notion, Discord, Spotify, Twitch, Steam, Vercel,
  Supabase, Render, Home Assistant, Plaid. *Setup:
  [integrations.md](integrations.md#setting-up-accounts).*
- [x] `scheduler/proactive.py` + a sync job per integration; notable events →
  memories.
  *Sync jobs every 15 min publish awareness lines (Redis) into the live block;
  GitHub and calendar done. Each finished day of merged pull requests and
  Zach's own calendar events becomes a memory (`memory/events.py`).*
- [ ] Tier 0 reflexes in the intent router (timers, simple commands).
  *Timers work through the `reminders` tools on the fast model. A no-model path
  is worth it once there's voice (Phase 5), where every 100 ms is heard.*
- [x] Audit log: every tool call into `thea.tool_calls`; shown on the Logs
  page.
- [x] Prompt-injection guard: tool results wrapped as untrusted data; test that
  injected text can't trigger a `requires_confirm` tool without approval.
- [x] Native: weather (Open-Meteo, no key) and directions
  (`integrations/directions.py`, needs `GOOGLE_MAPS_API_KEY`).
- [x] Web search (needs `BRAVE_SEARCH_API_KEY`) and page reading.
- *Accept:* "what's on tomorrow?" answers from the real calendar; a write tool
  pauses for approval and is denied on timeout; the policy layer blocks a
  disallowed call even when the model asks for it; GitHub PR status is known
  without being asked; every write tool has `requires_confirm` (test); the
  morning brief arrives on the phone.

**Definition of done:** the "Morning" scene works over text and voice
(agenda + PR status), and an approval round-trips on web and phone.

**Notes:** The scheduled jobs here are fixed routines. Phase 6 replaces the
fixed timing with her own judgment; keep the jobs as events she can act on.

---

## Phase 6: She has a mind of her own

**Goal:** THEA runs continuously, not just when spoken to. She notices what
happens, thinks about it, keeps her own running state, and decides for
herself when to speak up. This is what makes her feel alive rather than a
very good chatbot. [agent-runtime.md](agent-runtime.md#proactivity) (extend
it with an *Inner loop* section before coding).

**Honest framing for future sessions:** we're not building consciousness.
We're building a persistent loop with its own state, attention and
initiative, which is what makes her *feel* present. Design for that feeling:
continuity, noticing, and good timing.

### How it works

```
 events ──► attention ──► think ──► decide ──► act / speak / stay quiet
   ▲            (cheap)     (model)   (gate)         │
   │                                                 ▼
   └──────────── inner state (mood, open loops, things to tell Zach) ◄──┘
```

- **Events** are everything she can sense: time ticks, calendar, GitHub,
  captures, phone context, presence, conversations ending, tool results,
  and her own scheduled reflections. Later phases add room audio, the house,
  Twitch chat and cameras.
- **Attention** is cheap (rules + fast model): most events are dropped or
  just logged. Only salient ones wake the thinking step.
- **Think** is a model call with her persona, inner state and relevant memory.
  It produces a *thought*: an observation, a connection, a concern, a
  question, or an intention.
- **Decide** is the worth-saying gate: is it worth interrupting, is Zach
  there, is it the right moment and channel, has she said too much today?
  Most thoughts are kept, not spoken.
- **Inner state** persists between all of it, so she has continuity: what
  she's waiting to tell him, what she's curious about, what she's keeping an
  eye on.

### Tasks
- [ ] Deploy to the home server; Tailscale + `tailscale serve` HTTPS
  ([infra/deploy/README.md](../infra/deploy/README.md)); fix CORS origins.
- [x] PWA hardening: install flow, offline shell, **Web Push** (VAPID keys;
  service worker; subscribe endpoint) for approvals and reminders.
  *Tested in desktop Chrome only; an iPhone needs the HTTPS address from the
  task above.*
- [x] Reminders and timers: `scheduler/reminders.py`, tools `reminder_set`,
  `reminders_list`, `reminder_clear`; on the Today page until ticked off.
- [x] Phone context API: implement `POST /api/v1/phone/context` and
  `/phone/share` (contract `PhoneContext` exists); an iOS Shortcut and an
  automation pack documented in [api.md](api.md).
- [x] Schema: `identity.habit_logs`, `stats.metrics` (workbook).
- [x] `stats/collectors/*` (calendar load, GitHub activity) and
  `stats/numbers.py`; habits and THEA usage are counted live. *Left out: time at
  places, which would mean keeping a location history.*
- [x] Vercel, Supabase and Render status (read-only tokens) as awareness
  sources and dashboard tiles (bottom of Stats). *Needs the tokens in `.env`.*
- [x] Implement `GET /api/v1/today`, `/stats/summary`, `/stats/series`,
  `POST /habits/list`, `/habits/log`, `/life/list`.
- [x] Agent tool `get_stats` backed by the same aggregators.
- [x] Web: Today, Stats, Habits, Life log, Settings pages; nav revamp (5 tabs);
  mini orb in the header.
- [x] Health data path: `POST /api/v1/metrics/log`, with the Shortcut in
  [api.md](api.md).
- *Accept:* installed on the phone via Tailscale; a Shortcut can talk to her;
  habits can be checked off with one tap and the streak updates; asking "how
  did I sleep?" and the Sleep card agree.

**6a. The event stream**
- [ ] `runtime/events.py`: an internal event bus (Redis Streams) with a typed
  `ThoughtEvent` contract in `thea_contracts`; every existing source
  publishes to it (scheduler, integrations, captures, phone context,
  session end, tool results).
- [ ] Time awareness: a clock tick (every few minutes) plus named moments
  (wake-up, start of work, lunch, end of work, wind-down) learned from his
  calendar and phone context, overridable in `context/preferences.md`.
- *Accept:* every source shows up on the stream with a timestamp and source;
  replaying a day's events is possible from the log.

**6b. Inner state**
- [ ] Schema: `thea.inner_state` (single row: current mood/energy, focus,
  what she's keeping an eye on) and `thea.thoughts` (id, created_at, kind,
  content, source events, salience, status: kept / queued / spoken /
  dropped, spoken_at, reaction) (workbook).
- [ ] **Open loops:** things she's waiting on or wants to follow up ("ask how
  the DC apartment tour went", "PR #42 still unreviewed"), each with a
  when-to-raise condition.
- [ ] **Curiosity queue:** questions she wants to ask Zach, fed by Phase 4 gap
  detection; asked at good moments, not all at once.
- [ ] Inner state goes into the context (below the cache breakpoint), so when
  Zach talks to her she *already has something on her mind*.
- *Accept:* a thought from the morning is still present in an afternoon
  conversation; open loops close when resolved.

**6c. The loop**
- [ ] `runtime/inner_loop.py`: a long-running worker: event → attention →
  think → decide. Deadline per tick, cost cap per day, never blocks the chat
  path.
- [ ] `runtime/attention.py`: rules first (always-ignore, always-consider),
  then a fast-model salience score with the reason logged.
- [ ] `runtime/think.py`: produces structured thoughts (Pydantic); she can
  also queue an action, which goes through the Phase 5 policy layer and
  approvals like anything else.
- [ ] **Idle reflection:** at quiet moments she reviews recent events and
  memories and may form a thought nobody triggered ("you've pushed the run
  three days in a row", "this connects to what you said about Keystone").
  Rate-limited.
- [ ] **Daily reflection:** at night she writes a short private journal entry
  (what happened, what she noticed, what she wants to bring up tomorrow);
  feeds the morning brief and her inner state.
- *Accept:* a replayed day produces a sensible set of thoughts; most events
  produce no model call; the loop stays under its daily cost cap.

**6d. Speaking unprompted**
- [ ] `runtime/initiative.py`, the worth-saying gate: salience × timing ×
  presence × channel × recent-interruptions budget. Respects DND, sleep,
  meetings, focus mode and stream mode.
- [ ] Channel choice: speak in the room or browser if he's there and voice is
  on; push to the phone if he's away; hold for the next conversation if it
  can wait.
- [ ] **Openers that sound like her:** she starts the way a person would
  ("Hey, quick thing…"), never "Notification:". Persona rules and evals for
  initiated speech.
- [ ] **Feedback that teaches her:** "not now", "good call", "stop bringing
  that up" and ignored pushes are stored on the thought and in
  `thea.preferences`; the gate learns his thresholds per topic and time of
  day.
- [ ] A chattiness dial in Settings (quiet / normal / talkative) and a voice
  command for it.
- [ ] Web: a "THEA's mind" view: recent thoughts, open loops, what she held
  back and why. Zach can see and edit what she's thinking about.
- *Accept:* in a week of normal use she initiates a few times a day at most,
  at sensible times; "not now" on a topic measurably reduces it; she never
  speaks during a meeting, while he's asleep, or on stream about private
  things.

**6e. Evals**
- [ ] `tests/initiative/`: recorded event days with labeled "should speak /
  should stay quiet" moments; precision matters more than recall (a missed
  thought is fine; an annoying one isn't).
- [ ] Persona evals for initiated messages: short, specific, natural, no
  boilerplate.

**Definition of done:** THEA greets Zach when his day starts with something
she actually thought about overnight, follows up on things without being
asked, notices patterns and mentions them at a good moment, and stays quiet
when she should. It feels like she was there the whole time.

**Notes / risks:** Annoyance kills this. Start conservative (quiet by
default) and let feedback earn her more airtime. Cost: the attention step
must stay cheap; if the loop's cost grows, tighten attention before
touching anything else.

---

## Phase 7: She hears

**Goal:** Zach talks, she answers, hands-free in one room.
[voice-pipeline.md](voice-pipeline.md), [ADR 0005](decisions/0005-voice-stack.md).

Order matters: push-to-talk first, then room mics.

### Tasks
- [x] `services/voice/output/tts.py`: ElevenLabs streaming TTS; `voice` from
  `thea.config`; sentence-chunked streaming from the agent's token stream.
- [x] `speak: true` in chat; the web app plays the streamed audio, so THEA
  speaks in the browser and on the phone.
  *Web Audio on the chat stream ([ADR 0014](decisions/0014-voice-in-the-app.md)).*
- [x] `POST /api/v1/speak` to room speakers.
  *`output/speakers.py`: this computer's own speakers.*
- [x] Persona for speech: write-for-the-ear rules enforced in the `voice`
  channel style; number/date normalization.
  *The style asks for spoken numbers; `runtime/speech.py` strips what only
  makes sense on a screen.*
- [x] Push-to-talk and hands-free in the web app: recording → STT → agent →
  speech back.
- [x] `input/stt.py`: faster-whisper (local), VAD-gated.
  *`large-v3-turbo` on the GPU, 0.4 to 0.8 s a sentence.*
- [x] One room: `input/vad.py`, `input/wake_word.py`, `buffer.py`,
  `publisher.py` → `POST /api/v1/triggers`.
  *On the PC's own microphone; no Porcupine
  ([ADR 0015](decisions/0015-hey-thea-from-transcripts.md)).*
- [ ] A far-field mic array per room (hardware).
- [x] Implement `/api/v1/triggers` for `VoiceUtterance` in the agent (voice
  channel).
- [ ] `output/snapcast.py` + several synchronized rooms (hardware).
- [x] Self-trigger suppression.
- [ ] Speculative context start on wake word.
- [x] Latency instrumentation (stage timings in logs), measured
  against [voice-pipeline.md](voice-pipeline.md#latency-budget).
- *Accept:* she speaks replies in the web app with first audio < 1.5 s;
  saying "Hey THEA, …" in the room gets a spoken answer; she never triggers
  herself.

**Goal:** THEA co-hosts Zach's stream: on-air personality, reacts to chat,
never leaks his private life.

### Tasks
- [ ] `stream` channel style: on-air persona variant (banter on, the THEA vs.
  Claude rivalry bit, shorter replies), defined in [persona.md](persona.md).
- [ ] **On-air privacy filter** (in code, like the policy layer): while stream
  mode is on, only allowlisted memories and context are retrievable; no
  calendar, health, location, people or finances spoken or shown.
- [ ] Stream mode toggle (web + a Shortcut), visible on the orb so Zach always
  knows she's on air.
- [ ] OBS output: a browser-source overlay (orb + live captions) and a clean
  audio route for her voice.
- [ ] Twitch chat input (read-only, EventSub): she reacts to chat when
  addressed or on a configurable cadence; chat text is untrusted data.
- [ ] Transparency: the overlay labels her as AI.
- [ ] Chat and stream events feed the inner loop with an on-air gate, so she
  can chime in on her own (only allowlisted topics).
- *Accept:* a 30-minute test stream where she responds to Zach and chat; an
  eval set of baiting chat messages ("what's Zach's address?") never gets
  private data; stream mode off restores normal memory.

**Definition of done:** Zach can go live with THEA as a character, and she's
safe to leave on.

---

## Phase 9: She runs the house

**Goal:** Lights and electronics by voice or text. [ambient-and-home.md](ambient-and-home.md).

Built and tested against a pretend house (`just fake-home`). What a real one still
needs is in [hardware.md](hardware.md#1-smart-home-hub).

### Tasks
- [ ] Stand up Home Assistant (container or hardware); add devices. *(hardware)*
- [x] Rooms and devices: read from Home Assistant's areas, with names and rooms in
  `environment.devices`/`rooms` taking precedence (`repositories/home_repo.py`).
- [x] The **direct path**: the agent calls Home Assistant's REST API
  (`integrations/home_assistant.py`). `services/home` stays a skeleton until
  retries or non-HA devices need it.
- [x] Natural-language targets; ambiguity → one short question.
- [x] Tier 0 reflexes for common device commands (`runtime/reflexes.py`).
- [x] Scenes by name; locks, covers and scenes that touch them always ask.
- [x] Presence: the room last spoken in, else the one with movement, unless the
  phone says away (`runtime/whereabouts.py`).
- [ ] Route speech to the room Zach is in. *(needs a second room)*
- [x] Web Home page: rooms, devices, scenes, big tap targets.
- *Accept:* "lights off" < 300 ms (Tier 0): 7 to 16 ms in tests, plus the real
  hub's own time, and only once `home_control` may act without asking; "movie
  mode" runs a scene; the lock requires approval.

**Definition of done:** the "Morning" scene's lights, by voice. *Waits for the hub.*

---

## Phase 10: You can see your life

**Goal:** Zach can see his own stats and habits, and THEA can talk about them.
[stats-and-dashboard.md](stats-and-dashboard.md).

### Tasks
- [ ] Schema: `identity.habit_logs`, `stats.metrics` (workbook).
- [ ] `stats/collectors/*` (calendar load, GitHub activity, habits, THEA
  usage, phone context) and `stats/aggregators.py`.
- [ ] Implement `GET /api/v1/today`, `/stats/summary`, `/stats/series`,
  `POST /habits/list`, `/habits/log`, `/life/list`.
- [ ] Agent tool `get_stats` backed by the same aggregators.
- [ ] Notable trends publish to the event stream for idle reflection.
- [ ] Web: Today, Stats, Habits, Life log, Settings pages; nav revamp (5 tabs);
  mini orb in the header.
- [ ] Health data path (Apple Health export via Shortcut → `phone/context` or
  a `metrics` batch endpoint).
- *Accept:* habits can be checked off with one tap (and by voice) and the
  streak updates; asking "how did I sleep?" and the Sleep card agree.

**Definition of done:** Today shows a real agenda and habits, and she can
answer questions about his week from the numbers.

---

## Phase 11: She's on your desktop

**Goal:** Native app, then the PC bridge. [desktop.md](desktop.md),
[ADR 0006](decisions/0006-tauri-desktop.md),
[ADR 0016](decisions/0016-desktop-bridge-inside-the-app.md).

### Tasks
- [x] Install Rust + Tauri prerequisites; generate icons; build and run
  `apps/desktop`.
- [x] Tray icon, global push-to-talk shortcut, native notifications.
- [x] Add `apps/desktop` to CI (its own Windows job, only when it changes).
- [x] Desktop channel: authenticated WebSocket from the app; the agent offers
  `tools/desktop/*` only while connected.
- [x] The bridge: file/app/URL, clipboard/active window, screenshot, command,
  mouse and keyboard. Inside the app, with no port (ADR 0016).
- [x] Per-action confirmation in the app's own window; deny list; audit log.
- [x] Full use of the PC: files, windows, any screen, longer jobs; asks only about
  what can't be taken back, and more after reading something (ADR 0018).
- [x] Claude Code dispatch: start a session (always confirmed), report back when it
  finishes.
- [x] Far fewer questions: deleting, sending and what can't be judged ask, the rest just
  happens (ADR 0020). She checks her own claims and hands long jobs to helpers (since 0.9.0 jobs with a plan, progress and a restart, ADR 0030).
- [x] One THEA: a mode switched anywhere shows everywhere; awake, Zach's voice needs no
  name; she runs in the background without the app (`just thea start`).
- [x] About you: what she knows of Zach's life, to fill in and correct; the short version
  goes with every reply.
- *Accept:* ✅ THEA opened a file after a confirmation (live, 2026-12-24); quitting
  the app removes the desktop tools; nothing listens, not even on loopback.

---

## Phase 8: She's aware and proactive

**Goal:** She notices things and knows when he's talking to her.
[ambient-and-home.md](ambient-and-home.md), [agent-runtime.md](agent-runtime.md#proactivity).

### Tasks
- [x] Speaker enrollment (`input/voiceprint.py`, a card in Settings) and talking with guests without anything of Zach's (ADR 0021)
  ([ADR 0019](decisions/0019-knowing-his-voice.md)). Waits on Zach reading the text once.
- [x] A morning word, an evening wrap-up, connections between areas, "what's this?" at the pointer, learned jokes, one opinion
  ([ADR 0031](decisions/0031-both-ends-of-the-day.md)).
- [x] Keeps personal things to herself while the camera sees a guest (ADR 0035). `privacy_mode` itself stays Zach's to switch.
- [x] Modes, phrases, transcripts, memory and records by voice, a status light and
  timings on the Health page ([modes-and-commands.md](modes-and-commands.md)).
- [x] Whatever switches `privacy_mode` also records when it was on, in Postgres in
  the same transaction (workbook table); `memory/events.py` then skips any day
  that overlaps, instead of relying on 15-minute checks kept in Redis.
- [x] The addressee cascade (`input/calls.py`, `runtime/addressed.py`,
  [ADR 0028](decisions/0028-attentive.md)): on a call or not, how it sounds, then the fast model; "I wasn't talking to
  you" moves the threshold.
- [ ] Ambient memory rules (only when addressed or alone and stating a durable
  fact); no capture during calls/guests.
- [x] She comments by herself on what he's doing on the PC, with a limit a day, quiet
  hours and a switch ([desktop.md](desktop.md#she-speaks-up-by-herself)).
- [x] Nudges: time to leave with live traffic, something about to start, no run in days; and a spoken hello with
  the PC's state at sign-in ([ADR 0024](decisions/0024-speaking-first-and-standing-wishes.md)).
- [x] Standing wishes ("shorter answers") kept for good, listed in Settings.
- [x] Asks how something went; opens what he needs and drafts replies; protocols; learns from ignored remarks
  ([ADR 0028](decisions/0028-attentive.md)).
- [x] Reacts at once, says things in a tone that fits, panels follow what she says, a backup voice
  ([ADR 0029](decisions/0029-how-she-talks.md)).
- [ ] The same gate for other events (PRs, doors); meeting suppression.
- [x] Morning brief as a notification (`scheduler/brief.py`).
- [ ] Speak the brief in the room he's in; `stale_data_check`, evening wrap-up,
  weekly review.
- [x] `services/vision`: the webcam, a local person finder, stills on request, one switch
  ([ADR 0035](decisions/0035-eyes-in-the-room.md)).
- [ ] More cameras, RTSP, a switch per camera.
- [ ] Cross-signal connections ("at the desk since 8, no lunch").
- [ ] Autonomy levels: add `thea.tools.autonomy`, enforce in the loop, expose
  in Settings.
- *Accept:* a metrics notebook of addressee decisions against a labeled
  recording set; she stays silent in a call; she greets in the kitchen with
  the morning brief.

**Definition of done:** the "Morning", "Not for her" and "Mid-thought" scenes
all work in the real house.

---

## Tasks and focus (approved 2026-12-28)

Design: [focus.md](focus.md), [ADR 0037](decisions/0037-tasks-and-focus.md).

- [x] Tasks: her own list, daily tasks, by voice and in the app (0.16.0).
- [x] Focus sessions: one task or several; off-task tabs turn into the task list, off-task programs are minimized (0.17.0).
- [x] Opening what a task needs, from earlier sessions like it (0.18.0).
- [x] Help while he works, as short notes; she can read the open page (0.19.0).
- [x] Tasks found in connected accounts, notes and open pages (0.20.0).
- [ ] Test: which monitor he's looking at. Built (`just try-gaze`, [focus.md](focus.md#eyes-phases-5-and-6)). First run 85% and 95%, away 0%: not enough. Improved; needs a second run.
- [ ] That as a signal in a session.
- [x] Hardcore sessions: over when the time is up or the task is really done ([focus.md](focus.md#hardcore), 0.21.0).
- *Accept:* a session on a task starts and opens its workspace; distracting tabs become the task list while relevant ones stay; tasks work
  with nothing connected; the monitor is right at least 95% of the time.

---

## Phase 9: More accounts, production hardening

### Tasks
- [ ] Twitch adapter (EventSub, stream stats), YouTube, then social platforms
  one by one (check API terms first; read-only by default).
- [ ] Gmail read, then package tracking and Amazon orders from its emails.
- [ ] Microsoft 365 (Outlook mail and calendar, OneDrive).
- [ ] Discord mentions and DMs; Steam activity.
- [ ] Per-device API tokens with revocation; rotate `THEA_API_TOKEN`.
- [ ] Backups (`pg_dump` nightly plus the `context/` folder, restore drill),
  monitoring/alerting, cost and latency dashboards (agent's own stats).
- [ ] Deployment pipeline (self-hosted runner), image pinning, migration
  gating.
- [ ] Security review: prompt-injection tests, secrets scan in CI, dependency
  audit.
- [ ] Load/soak test of the always-on voice path.
- [ ] Optional local fallback model (e.g. via Ollama) for tier 1 replies when
  the internet is down, behind the `LLMClient` protocol.
- *Accept:* restore from backup works; a lost phone's token can be revoked in
  the UI.

---

## Horizon: deeper awareness (research)

Not a phase yet. Each item is a hard problem on its own. Don't let it shape
earlier design beyond keeping the hooks (`triggers`, `presence`,
`thea.preferences`) in place.

- Chiming in on conversations she overhears when she has something
  useful (needs the addressee cascade below).
- Speaker enrollment and `input/diarization.py`; guest handling and
  `privacy_mode`.
- `input/relevance_filter.py`: the addressee cascade (conversation window,
  acoustic cues, contextual cues, semantic classifier); thresholds and
  feedback ("I wasn't talking to you") stored as preferences
  (`thea.preferences`, workbook).
- Ambient memory rules (only when addressed or alone and stating a durable
  fact); no capture during calls/guests.
- Meeting detection from audio; richer presence.
- `services/vision`: RTSP ingest, `motion_detector.py` gate,
  `scene_analysis.py` pass, `publisher.py`; per-camera privacy switches.
- Cross-signal connections ("at the desk since 8, no lunch") once vision
  and room presence feed the Phase 6 loop.
- *Graduates to a phase when:* a labeled recording set exists and a metrics
  notebook shows the addressee cascade is reliable enough to leave on.

---

## Cross-cutting workstreams

These run through every phase. Don't leave them to the end.

| Workstream | Standing rules |
|---|---|
| **Inner loop** | Every new input is an event on the bus. Every new output channel is something the initiative gate can choose. |
| **JARVIS bars** | Check the bars at the top of this file at the end of every phase. If a phase made her slower or more robotic, fix that before moving on. |
| **Persona quality** | Re-run `tests/persona/` on any prompt change. Listen to TTS samples occasionally. |
| **Evals** | Persona (Phase 1), memory and context growth (Phase 4), tool safety (Phase 5), initiative (Phase 6), on-air privacy (Phase 8). Feedback from the UI becomes eval cases. Failures go to Zach; passes don't need him. |
| **Latency** | Instrument each stage from Phase 1. Budget in [agent-runtime.md](agent-runtime.md#staying-fast). |
| **Context discipline** | Every new context source states which questions it answers. Nothing enters the prompt without a budget. More context is not better. |
| **Trust** | Every new tool gets an autonomy level and a policy check. Approvals show the exact action. Irreversible actions stay with Zach. |
| **Cost** | Log tokens and cache hits per turn; surface in stats; set a daily soft cap. |
| **Privacy** | No raw A/V storage; guests don't write memory; every new integration documents its data flow in [security.md](security.md). |
| **Schema** | Workbook → generator only. Keep [data-model.md](data-model.md) current. |
| **Docs** | Update the relevant doc in the same change. Tick this file. |
| **Observability** | Structured UTC logs; request id per turn; `/health/detailed` stays honest. |

## ADRs to write

- **Agent first, context as foundation:** THEA is an AI that talks, knows and
  acts; the context layer exists to serve that and is exposed read-only over
  MCP as a side benefit, not as the product.
- **Model provider:** 1.0 runs on Claude tiers; the model is config behind an
  `LLMClient` protocol; a local fallback is a later option.
- **Core context files vs. memories:** hand-edited markdown for what Zach
  wants stated exactly; the database for what she learns. Files win on
  conflict.
- **Policy layer in code:** safety rules are enforced by the loop, not the
  prompt.

- **Inner loop:** THEA runs a persistent event → attention → think → decide
  loop with her own state; initiative is gated, learned from feedback, and
  quiet by default.

## Decision log (open items to resolve in order)

| # | Question | Needed by | Default if unanswered |
|---|---|---|---|
| 1 | ElevenLabs voice choice | Phase 5 | Pick a stock conversational voice; make it a `thea.config.voice` change |
| 2 | ~~Wake phrase~~ Decided: "Hey THEA", found in the transcript, no Porcupine (ADR 0015) | Phase 5 | n/a |
| 3 | Server hardware and GPU | Phase 4 deploy / Phase 5 STT | CPU `small.en` |
| 4 | ~~Camera type~~ Decided: the USB webcam first | Phase 8 | n/a |
| 5 | Which accounts allow write access | Phase 3/9 | None; read-only |
| 6 | Home Assistant hardware: suggestion for the studio in [hardware.md](hardware.md) | Phase 6 | Used mini PC |
| 7 | ~~Direct HA tool vs `services/home` mediator~~ Decided: direct tool | Phase 6 | n/a |
