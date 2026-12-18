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
| 1 | She talks (text, persona, sessions, context foundation) | ⬜ next |
| 2 | She speaks (ElevenLabs voice in web and phone) | ⬜ |
| 3 | She's in your pocket (home server, Tailscale, PWA, Action button, quick capture) | ⬜ |
| 4 | She knows you (memory, reasons, interview mode, memory evals, MCP context server) | ⬜ |
| 5 | She does things (tools, policy layer, autonomy levels, approvals, calendar, GitHub, morning brief) | ⬜ |
| 6 | She has a mind of her own (inner loop, event stream, thoughts, speaking unprompted) | ⬜ |
| 7 | She hears (push-to-talk, STT, wake word, one room) | ⬜ |
| 8 | She's on the stream (on-air persona, OBS output, privacy filter, Twitch chat) | ⬜ |
| 9 | She runs the house | ⬜ |
| 10 | You can see your life (dashboard, stats, habits, health) | ⬜ |
| 11 | She's on your desktop | ⬜ |
| 12 | More accounts, production hardening | ⬜ |
| — | Horizon: deeper awareness (addressee detection, diarization, vision) | research |

**Why this order:** each phase changes how Zach uses her. She talks, then you
hear her, then she's in your pocket, then she knows you, then she does things
for you, then she starts thinking and speaking on her own, then she hears
you, then she's on stream, then she runs the house. Dashboards and the
desktop app come after the JARVIS core is working.

**The inner loop is the spine.** From Phase 6 on, every phase plugs new
*senses* into it (room audio in 7, Twitch chat in 8, the house in 9, stats in
10, the desktop in 11, cameras on the Horizon). Build new inputs as events on
the bus, not as one-off handlers, so she can notice and think about
everything she can sense.

## Starting values and conventions to reuse

- **Models** (verify current IDs with the `claude-api` skill before
  hard-coding; they're data in `thea.config`): `default_model` Sonnet-class,
  `fast_model` Haiku-class, deep work Opus-class. Embeddings: Voyage, 1536-d.
  The provider is swappable config, not an assumption
  ([ADR 00xx: model provider](decisions/)).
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
- [ ] Move `thea.memories` into the workbook registry; delete the generator
  fallback.
- [ ] Add `thea.conversations`, `thea.messages`, `thea.tool_calls`.
- [ ] `just gen-schema`; review the diff; apply migrations (`just db`).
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
- [ ] `thea_db/repositories/config_repo.py`: `get_config()` (single row).
- [ ] `prompts_repo.py`: `active_prompts(context)`.
- [ ] `profile_context_repo.py`: `get_profile_block()` (profile, personality,
  context).
- [ ] `conversation_repo.py` (new): create/append/list/get conversations and
  messages.
- [ ] `session_store.py`: Redis working memory (keys and TTLs in
  [memory.md](memory.md#redis-working-memory)); session lookup by recency so
  sessions span channels.
- *Accept:* repository tests against a real Postgres/Redis.

**1c. Context foundation**
- [ ] Core context files: a `context/` folder outside the repo (path in
  `thea.config.context_dir`) holding hand-editable markdown: `identity.md`
  (who Zach is, values, how he decides), `preferences.md` (how THEA should
  behave with him), `now.md` (current focus, what's going on this month).
  These are the facts Zach wants stated exactly, not inferred. Ship a
  template in the repo (`context.example/`), never the real files.
- [ ] `context_files.py`: load and cache the files; reload on change.
- [ ] **Context budget:** a per-turn token budget per layer (core files,
  profile, retrieved memories, history) in `thea.config`; the builder trims
  to budget, lowest-priority first, and logs what it dropped.
- *Accept:* editing `now.md` changes her next reply without a restart; a turn
  never exceeds the budget (test with oversized fixtures).

**1d. The persona**
- [ ] Write `runtime/prompts/core.md` from [persona.md](persona.md) (the
  versioned fallback); `prompt_loader.py` prefers an active `thea.prompts`
  row named `core`, else the file.
- [ ] Persona rules to add to [persona.md](persona.md): she has opinions and
  pushes back; she uses what she knows without announcing it; **she says
  when she's guessing vs. when she knows**; she never recites his profile
  back to him.
- [ ] `context_builder.py`: assemble layers in cache order
  ([agent-runtime.md](agent-runtime.md#prompt-caching)); stable prefix
  byte-identical across turns (test it). Core context files sit in the
  stable prefix; `now.md` and retrieval go below the cache breakpoint.
- [ ] Channel-style blocks (`web`, `phone`, `voice`, `desktop`, `stream`).
- *Accept:* a snapshot test proving the prefix is identical turn to turn; a
  banned-phrase test over canned model outputs
  (`tests/persona/test_banned_phrases.py`).

**1e. The model**
- [ ] `llm/claude_client.py`: async Anthropic client, prompt caching (cache
  breakpoint after the stable prefix), streaming, retries/timeouts, model
  from `thea.config`. The only Claude caller in the repo, behind an
  `LLMClient` protocol so the provider can be swapped.
- [ ] `runtime/loop.py`: single-turn loop without tools yet; strict role
  alternation; per-turn budget.
- [ ] `runtime/intent_router.py`: tiers 1–2 only for now (tier 0 arrives with
  tools).
- [ ] Latency instrumentation from day one: stage timings per turn in
  structured logs (context build, time to first token, total).
- *Accept:* tests with the Anthropic client stubbed; one opt-in live test
  (`pytest -m live`, skipped without a key); typed first token < 1 s in the
  live test.

**1f. API + web**
- [ ] Implement `POST /api/v1/chat` and `/chat/stream` (SSE),
  `POST /api/v1/sessions/list`, `GET /api/v1/session`.
- [ ] Implement the WebSocket `/api/v1/ws` for streaming + session events
  (auth already done).
- [ ] Web: streaming replies in `talk-panel.tsx`; **token pairing screen**
  (Settings → paste `THEA_API_TOKEN`; `apiToken.set`); load history on
  refresh; Logs page lists sessions.
- [ ] Feedback on every reply: thumbs up/down and "that's wrong", stored
  against the turn (becomes eval data in Phase 4).
- *Accept:* typed chat works end to end; refresh keeps history; a second
  browser/device continues the same session; `/health/detailed` reports real
  Postgres/Redis status.

**1g. Persona evaluation**
- [ ] `tests/persona/` golden conversations with an LLM-judged rubric (opt-in,
  `-m live`): no boilerplate, brevity, uses a known fact naturally, pushes
  back when Zach is wrong, flags a guess as a guess, no lists in the `voice`
  channel.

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

---

## Phase 4: She knows you

**Goal:** Things Zach tells her stick, come back at the right moment, and stay
true over time. This is the context layer: curated, structured and tested,
serving the agent rather than replacing it. [memory.md](memory.md) is the
design.

### Tasks

**4a. Memory that holds reasons**
- [ ] Schema: `thea.memories` gets `status`, `superseded_by`,
  `last_recalled_at`, `reason` (why, when Zach gave one), `source` (session,
  capture, interview, file) (workbook).
- [ ] `memory/writer.py`: Voyage embeddings (1536-d), insert, dedupe by
  similarity threshold.
- [ ] `memory/extraction.py`: fast-model pass → structured operations
  (`remember`, `update_fact`, `link`, `forget`) validated with Pydantic.
  Keep the reason behind a decision, not just the decision.
- [ ] **Checker pass:** a separate fast-model call reviews proposed
  operations before commit (is this durable? is it actually what Zach said?
  does it conflict with a core context file?). Rejections are logged.
- [ ] Trigger extraction on session idle (Redis TTL event or a scheduler
  sweep) and via `POST /api/v1/sessions/end`.
- [ ] Quick captures from Phase 3 are processed into tasks/ideas/memories.

**4b. Retrieval, inside the budget**
- [ ] `memory_repo.py` + `memory/retrieval.py`: pgvector search, scoring
  (similarity × recency × salience + entity boost), entity-linked retrieval,
  top ≈ 6, capped by the Phase 1 context budget.
- [ ] Wire retrieval into `context_builder.py` (below the cache breakpoint).
- [ ] **Provenance per turn:** log which memories and context files went into
  each reply; web "why did you say that?" on any reply.

**4c. Getting what's in his head**
- [ ] **Interview mode:** "THEA, interview me about X" (or a scheduled prompt)
  → she asks focused questions to fill gaps (values, routines, how he makes
  decisions, how she should handle edge cases) and proposes updates to the
  core context files as a diff Zach approves.
- [ ] Gap detection: track topics she's asked about but knows little of;
  suggest an interview when a gap keeps coming up.

**4d. Staying true**
- [ ] "Forget that" flow: explicit user command and the web browser delete.
- [ ] `scheduler/jobs/daily_synthesis.py`: nightly consolidation + rewrite of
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

---

## Phase 5: She does things

**Goal:** Tools, with real trust controls, plus the first integrations
(calendar, GitHub) and the morning brief. [integrations.md](integrations.md)
is the design.

### Tasks

**5a. Trust, built first**
- [ ] **Policy layer in code** (`runtime/policy.py`): rules the loop checks
  before any tool call runs (never spend, post, send or unlock without
  approval; deny list; per-integration scopes). Not in the prompt; the model
  can't talk its way past it. Test it.
- [ ] **Autonomy levels:** `thea.tools.autonomy` (0 = suggest only, 1 = act
  with approval, 2 = act and tell, 3 = always confirm, security);
  enforced in the loop; shown and editable in Settings. Trust expands one
  tool at a time.
- [ ] **Approvals:** pending approval in Redis → pushed on the WebSocket and
  Web Push → `POST /api/v1/approvals/resolve`; timeout = deny. Approval cards
  show the **exact action** (recipient, verbatim text, amount); never
  batched; irreversible actions are marked.
- [ ] Audit log: every tool call into `thea.tool_calls`; shown on the Logs
  page.
- [ ] Prompt-injection guard: tool results wrapped as untrusted data; test that
  injected text can't trigger a `requires_confirm` tool without approval.

**5b. Tools and integrations**
- [ ] Credential store: `thea.integration_credentials` (workbook), encryption
  helper, [ADR 0009](decisions/0009-integration-credentials.md).
- [ ] `tools/registry.py`: load `thea.tools` ⨝ `thea.integrations`; honor
  `enabled`, `requires_confirm`, `autonomy`; stable tool list per session.
- [ ] Tool loop in `runtime/loop.py`: tool use, iteration cap, deadline,
  `POST /api/v1/stop`.
- [ ] `tools/mcp.py`: connect MCP servers from `thea.integrations` rows
  (Google Calendar, Notion first).
- [ ] `integrations/base.py` `Integration` ABC (exists as skeleton) +
  `integrations/google_calendar.py` and `integrations/github.py` (read first;
  webhook receiver for GitHub).
- [ ] Native: `tools/native/weather.py`, `maps.py`, timers and reminders.
- [ ] Tier 0 reflexes in the intent router (timers, simple commands): plain
  code, no model.

**5c. She brings things to you**
- [ ] `scheduler/proactive.py` + a sync job per integration; notable events →
  memories.
- [ ] Worth-interrupting gate + rate limit (simple version: priority rules and
  quiet hours; the smart version is on the Horizon).
- [ ] Scheduler jobs: `morning_brief` (agenda, PRs, weather, one thing from
  memory that matters today) and evening wrap-up, delivered by push and
  spoken if voice replies are on.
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
- [ ] `input/stt.py`: faster-whisper (local), VAD-gated.
- [ ] Push-to-talk: mic audio over the WebSocket → STT → agent → TTS stream
  back (web and phone).
- [ ] Interruptions: Zach talking over her stops her speech (barge-in).
- [ ] Room hardware: one mic array; `input/vad.py`, `input/wake_word.py`
  (Porcupine "Hey THEA"; see decision log), `buffer.py`, `publisher.py` →
  `POST /api/v1/triggers`.
- [ ] Sleep/wake phrases: "THEA, go to sleep" stops listening until the wake
  phrase; state shown on the orb.
- [ ] Implement `/api/v1/triggers` for `VoiceUtterance` in the agent (voice
  channel).
- [ ] Self-trigger suppression; speculative context start on wake word.
- [ ] Room speech and presence publish to the Phase 6 event stream, so the
  inner loop can speak in the room he's in.
- [ ] `output/snapcast.py` + room routing (later in the phase; one room works
  without it).
- [ ] Latency budget test covering the full loop (wake → first audio).
- *Accept:* push-to-talk works on web and phone; saying "Hey THEA, …" in the
  room gets a spoken answer with first audio < 1.5 s after he stops talking;
  she never triggers herself; barge-in works.

**Definition of done:** a hands-free spoken conversation in one room. This is
the JARVIS moment.

---

## Phase 8: She's on the stream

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

### Tasks
- [ ] Stand up Home Assistant (container or hardware); add devices.
- [ ] Map `environment.rooms`/`devices` ↔ HA entities
  (`home_assistant/entities.py`).
- [ ] Start with the **direct path**: HA as an MCP/REST tool from the agent;
  introduce `services/home` (`dispatch.py`, `client.py`, `POST /api/v1/commands`)
  where retries or non-HA devices need it.
- [ ] Natural-language target resolution ("the lamp by the couch") against
  the tables; ambiguity → one short question.
- [ ] Tier 0 reflexes for common device commands.
- [ ] Scenes/routines by name; security devices at autonomy level 3.
- [ ] Presence: fuse HA occupancy + speaker/room + phone location into
  Redis `presence`; route `SpeakCommand.rooms` from it.
- [ ] Web Home page: rooms, devices, scenes, big tap targets.
- [ ] HA state changes (doors, arrivals, sensors) publish to the event stream
  so she can notice and react ("you left the garage open").
- *Accept:* "lights off" < 300 ms (Tier 0); "movie mode" runs a scene; the
  lock requires approval.

**Definition of done:** the "Morning" scene's lights, by voice.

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
[ADR 0006](decisions/0006-tauri-desktop.md).

### Tasks
- [ ] Install Rust + Tauri prerequisites; generate icons; build and run
  `apps/desktop`.
- [ ] Tray icon, global push-to-talk shortcut, native notifications.
- [ ] Add `apps/desktop` to CI (build only on tags or a separate job).
- [ ] Desktop channel: authenticated WebSocket from the app; the agent offers
  `tools/desktop/*` only while connected.
- [ ] Bridge sidecar (MCP, `127.0.0.1`): open file/app/URL → clipboard/active
  window → screenshot → shell command (always confirmed, verbatim) → computer
  use.
- [ ] Per-action confirmation UI in the window; deny list; audit log; all
  through the Phase 5 policy layer.
- *Accept:* THEA opens a file after a confirmation; closing the app removes
  desktop tools from the next session; nothing listens on non-loopback.

---

## Phase 12: More accounts, production hardening

### Tasks
- [ ] YouTube, then social platforms one by one (check API terms first;
  read-only by default; any write at autonomy level 3).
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
| 1 | ElevenLabs voice choice | Phase 2 | Pick a stock conversational voice; make it a `thea.config.voice` change |
| 2 | Server hardware and GPU | Phase 3 deploy / Phase 7 STT | CPU `small.en` |
| 3 | Where `context/` and transcripts live on the server, and how they're backed up | Phase 1 / Phase 4 | A folder on the server, included in nightly backups |
| 4 | Which accounts allow write access | Phase 5 | None; read-only |
| 5 | Wake phrase and custom Porcupine keyword | Phase 7 | "Hey THEA" |
| 6 | What's allowlisted on stream | Phase 8 | Nothing personal; persona and public facts only |
| 7 | Home Assistant hardware | Phase 9 | Container on the server |
| 8 | Direct HA tool vs `services/home` mediator | Phase 9 | Direct tool first |
| 9 | Camera type | Horizon | RTSP IP cameras |
