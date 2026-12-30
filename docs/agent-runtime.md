# Agent runtime

How THEA decides, how fast she answers, and how much she's allowed to do on
her own. Requirement: **fast response time, but smart about it.**

## Model routing (the speed/intelligence trade)

Not every request needs the biggest model. The agent routes in tiers, and
models are named in `thea.config` (`fast_model`, `default_model`) so they can
change without code.

| Tier | When | Path | Target latency to first audio/text |
|---|---|---|---|
| **0: Reflex** | Unambiguous device/timer/volume commands ("lights off", "stop") | Regex/grammar + local rules → tool, no LLM | < 300 ms |
| **1: Fast** | Short factual or conversational turns, tool-light | `fast_model`, minimal context, no retrieval | ~ 0.8–1.2 s |
| **2: Default** | Normal conversation, memory-aware, a few tools | `default_model`, full context, prompt-cached | ~ 1.5 s |
| **3: Deep** | Planning, analysis, long documents, multi-step tool work | `default_model` (or larger), extended thinking, streams progress | seconds; she says she's on it |

The **intent router** (`runtime/intent_router.py`) picks the tier. Its rules:
- Start at Tier 0 with deterministic matching against known device phrases
  and `thea.tools` aliases.
- Otherwise ask a very cheap classifier (or the fast model with a tiny
  prompt) for `{tier, needs_memory, needs_tools}`.
- **Escalate** mid-turn: if the fast model signals it's out of its depth, hand
  off to Tier 2/3 without the user noticing (a short filler line covers the
  gap).
- Greetings and thanks take the fast tier on every channel. Questions and banter
  don't: the fast model drifts off the question, and isn't funny. Measured on the
  real prompt, Haiku 5.5's first words land in ~0.5 s against ~0.9 s for Sonnet 5.6
  ([ADR 0023](decisions/0023-models-that-think.md)), and our own per-turn overhead
  (DB, Redis, prompt assembly) is ~5 ms, so model choice is the latency lever.
- Effort is `low` for talking and `medium` once a turn works on the PC.
- A terse follow-up to a long, considered reply ("ok yes") stays on the
  default tier: it's continuing a real discussion, not small talk.

## Staying fast

- **Stream everything.** Tokens stream to the client; sentence boundaries
  stream to TTS. First audio before the answer is finished.
- **Prompt caching.** See below. The big stable prefix is paid for once.
- **Parallelize context gathering.** Postgres config/profile, pgvector
  retrieval, Redis session and calendar next-up run concurrently
  (`asyncio.gather`).
- **Precompute.** The stable profile block and persona are built at start-up
  and on change, not per turn.
- **Speculative start.** For voice, start context assembly on the wake word,
  before the utterance ends.
- **Never block on side effects.** Memory extraction, logging and stats
  updates run after the reply.
- **Warm connections.** Persistent HTTP/2 clients for Anthropic, Voyage,
  ElevenLabs, Home Assistant.
- **Backchannel.** For tool calls over ~1 s, a short spoken acknowledgement
  ("one sec") keeps it feeling alive.

## Prompt caching

Anthropic prompt caching makes the long prefix nearly free after the first
call. Protect it:

- Order the prompt **most-stable-first**: persona → stable profile →
  situational prompt → *(cache breakpoint)* → channel style → memories → live
  context → conversation. Channel style sits after the breakpoint because a
  conversation moves between devices; switching from web to phone must not
  rewrite the cache.
- The prefix must be **byte-identical** between turns of a conversation. No
  timestamps, no random ordering, no re-serialized JSON in it.
- Don't add or remove tools mid-conversation. The tool list is part of the
  prefix. Offer a stable set per session; availability changes apply to the
  *next* session.
- Strict user/assistant alternation; never inject synthetic user messages.
- Within a turn, messages are only ever added to, never edited or removed: the
  model checks its own earlier thinking against them and refuses a changed history.

## The turn loop

```
receive message ─▶ route (tier) ─▶ build context ─▶ call model (stream)
                                         ▲                │
                                         │          tool call? ──▶ confirm? ──▶ run tool
                                         └──────────── result ◀──────────────────┘
                                                          │
                                           final text ─▶ dispatch (channel, voice) ─▶ post-turn: log, extract memory, update stats
```

Safety valves in the loop: a maximum number of tool iterations per turn, a
per-turn token/cost budget, a wall-clock deadline, and an emergency stop
(`POST /api/v1/stop`) that cancels in-flight work and any queued actions.

**She checks her own claims.** When a reply says something was done and no tool did it, the loop sends her back to
do it or to say plainly that it wasn't. When one way fails she's told to look for another before giving up.

**Words that may not be for her.** Heard without her name, a turn may be answered with only `PASS`. Then nothing is
said, and the words are removed from the conversation, however the turn ended.

## Jobs

Long work becomes a job (`job_start`): the same model and tools in a turn of its own for up to an hour, while she keeps
talking. It gives a plan first, ticks off its steps and notes what it finds (`job_progress`), which every open screen
shows as a `jobs` event. It goes on after a restart. Its result comes back as a remark she can use, at once or at the time
asked for (`tell_at`). `job_stop` and `job_continue` pause it and go on. A job can't start jobs or switch modes. What it
read from other people counts as outside text for whoever uses the result, and in private mode it writes nothing down.
See [ADR 0030](decisions/0030-jobs-and-the-workshop.md).

## What she knows about Zach

- **In the cached prompt:** profile, personality, style and situation, fenced as data.
- **In every reply, after the cache:** one short line each for people, likes, goals, projects, routines and places,
  and which of these are still empty. She may ask one question about an empty one when it comes up by itself.
- **When it matters:** `records_search`. `record_save` writes, and asks first once she has read outside text.

Zach sees and corrects all of it on the About you page. Finances, health, plates, policies and serial numbers are
left out everywhere here.

## Autonomy levels

How much she may do without asking is a setting per *capability*, stored with
the tool (`thea.tools.requires_confirm`, plus an `autonomy` level to be
added). Defaults are conservative and loosen as trust is earned.

| Level | Behavior | Example |
|---|---|---|
| **0: Observe** | Reads and notices, says nothing | Watching GitHub activity, calendar changes |
| **1: Suggest** | Brings it up when relevant, doesn't act | "You've got a conflict Thursday" |
| **2: Act, then tell** | Does low-risk, reversible things on her own | Dim lights, set a timer, add a calendar reminder, log a habit |
| **3: Ask first** | Prepares the action; waits for a yes | Send a message, post, spend, unlock, delete |
| **4: Never** | Refuses regardless | Destructive operations on accounts, anything in the deny list |

Defaults by capability class:

| Class | Default level |
|---|---|
| Reading accounts (GitHub, Twitch, social, calendar, finance) | 0–1 |
| Smart-home comfort (lights, music, thermostat) | 2 |
| Smart-home security (locks, alarms, garage) | 3 |
| Writing to accounts (post, comment, email, DM, calendar invite to others) | 3 |
| Money (Plaid is read-only; any payment) | 3 / never |
| Desktop bridge | 2, and 3 for what counts ([ADR 0020](decisions/0020-asking-only-when-it-counts.md)) |

## Proactivity

Scheduled jobs and event triggers let her speak first, but **she earns the
interruption**:

- **Event triggers** (a PR finishes, a stream goes live, a door opens, a
  calendar item approaches) go through a *worth-interrupting?* check: urgency
  × relevance × his current state (in a meeting, asleep, DND, focused).
- **What he's doing on the PC** is the first of these that's built: [desktop.md](desktop.md#she-speaks-up-by-herself).
- **Nudges** and **the hello at sign-in**: [below](#nudges).
- **Moments**, when there's no reason on the screen: [below](#moments).
- **Catching up** and **routines**: [below](#catching-up).
- **Getting things ready** and **what he makes of it all**: [below](#getting-things-ready).
- **Scheduled jobs:** morning brief, evening wrap-up, stale-data nudges,
  nightly synthesis, weekly review.
- **Respect state.** `do_not_disturb`, meetings (calendar), sleep, and
  `privacy_mode` suppress speech; she queues non-urgent items for the next
  natural moment or for the dashboard.
- **Rate limit** unprompted speech; repeated dismissals reduce frequency.

### Nudges

`scheduler/nudges.py` looks every minute ([ADR 0024](decisions/0024-speaking-first-and-standing-wishes.md)):

| Nudge | When | Where |
|---|---|---|
| Time to leave | 10 minutes before leaving, from live traffic plus 5 spare. Needs an address on the event and one for home | Phone and out loud |
| About to start | 10 minutes before, when there's nowhere to drive | Phone and out loud |
| No run | 5 pm, after twice the usual gap and at least 4 days; not again for 3 days | Phone |

Each once. Out loud never includes the event's title, never happens in quiet hours or over a conversation, and at
most five times a day. Off with "Speaks up by herself", do-not-disturb, or in the modes asleep and off.

`runtime/arrival.py` says hello when Zach signs in to the PC: how long the start took, the PC's state, accounts that
dropped off, and what's left of the day. It waits for the room's voice, and writes a note on the desktop if that
doesn't come. Asleep for four hours or more, signing in wakes her; a nap, private and off stay as they are.

### Moments

`runtime/moments.py` looks every minute while someone's at the PC. Code decides that there's an occasion, the default model gets one look
(facts, what she knows, the last conversation, what she brought up lately) and may let it pass:

| Occasion | When |
|---|---|
| Late | Half past midnight to five, after half an hour at it; once a night |
| Long | Two and a half hours without a ten-minute break |
| How it went | The day after something he had planned (up to three days), between 9:00 and 21:00; one a day |

At most eight looks a day, ten minutes between remarks of any kind, and with the remarks about the screen at most twelve a day out loud; the
rest is a note on the desktop. The switch "Speaks up by herself", quiet hours, do-not-disturb and the modes apply as for those. Changed
`prompts/moment.md`? Run `pytest -m live -s services/agent/tests/persona/test_unprompted.py`.

### Seeing Zach

`runtime/eyes.py`, `channels/eyes.py`, `prompts/eyes.md` ([ADR 0035](decisions/0035-eyes-in-the-room.md)). `services/vision` sends a
label; `Eyes.saw` waits until things have settled and, with him alone, fetches one still. The fast model says what's to be seen and
whether it matters; a remark goes through the companion like any other, so the same limits and learned quiet apply. What she saw goes
into the live context for a day. `look_at_them` is the same look on request.

### Catching up

`runtime/catchup.py`, `runtime/missed.py` ([ADR 0034](decisions/0034-when-it-matters.md)). After an hour or more without a sign of Zach, using the
PC, speaking to her or the phone saying "home" counts as being back. Lights come up if all are off, and she says once what was missed. If
Zach speaks first, it's in that turn's context instead. Nothing missed, nothing said.

### Routines

`runtime/routines.py`: protocols, music, lamps and apps started on three of the last fourteen days at about this time. The question goes
through `runtime/offers.py`, so the same limits and the same yes apply.

### Getting things ready

[ADR 0028](decisions/0028-attentive.md). Both only while someone's at the PC and she's awake, and both off with "Gets things ready" in Settings.

- `runtime/preparing.py`: 3 to 16 minutes before an event Zach made himself, she searches for the words of its title and the fast
  model picks at most two files or folders by number. Downloads, temporary and program folders are never on the list.
- `runtime/mail_drafts.py`: every ten minutes she looks at new unread mail from people. The model sees one email and a first name,
  has no tools, and answers with a draft or nothing. Code decides who it goes to: whoever wrote. Each email once, 15 a day.

### Both ends of the day, and connections

[ADR 0031](decisions/0031-both-ends-of-the-day.md). `runtime/bookends.py`, each at most once a day while Zach is at the PC:

- **Morning** (5 to 11): a word about the day, with the day on the screen. Not after a hello at sign-in, which is the same thing.
- **Evening** (from 21:00, or an hour before the quiet hours): what got done, what's open, how tomorrow starts, with tomorrow on the screen.
- **A connection** (9 to 20, after ten minutes at it): two facts from different areas that change each other, and a suggestion.

"Starts and ends the day" in Settings switches the first two off. Changed `prompts/bookend.md`, `morning.md`, `evening.md`, `connect.md`
or the jokes part of `memory/prompts/extraction.md`? Run `pytest -m live -s services/agent/tests/persona/test_bookends_live.py`.

### Jokes

`runtime/humor.py` keeps up to six running jokes that landed, for 45 days, and counts the ones that fell flat. Both come from
the same look at a finished conversation that finds memories. They go with the live context, never into the cached prompt.
After a stressed conversation she leaves jokes out for twelve hours.

### When to be quiet

`runtime/reception.py` counts each remark as answered (Zach says something within two minutes) or ignored, by kind and part of the
day, in `stats.metrics` (area `learned`). What's mostly ignored comes up less, down to about one time in seven. "Not now" counts
three times and brings an hour of silence. A protocol can keep her quiet too. Reminders, nudges and questions aren't remarks.

Changed `prompts/addressed.md`, `preparing.md` or `mail_draft.md`? Run
`pytest -m live -s services/agent/tests/persona/test_attentive.py`.

## Failure behavior

- LLM down or slow → fall back to Tier 0 reflexes and a plain "I'm having
  trouble thinking right now"; device control keeps working.
- A tool fails → tell him in a sentence, say what she tried, don't loop.
- Actuator unreachable → say so, don't pretend it worked.
- Nothing retried silently for anything that spends money, sends a message or
  changes a lock.
