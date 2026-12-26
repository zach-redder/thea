# 0031: Both ends of the day, two things put together, pointing, jokes and opinions

**Status:** accepted (0.10.0)

## Context

THEA spoke up about one thing at a time: the time, the screen, something planned. Zach asked for the rest of what makes
Jarvis Jarvis: starting and ending the day, noticing that two things don't go together, "what's this?" while pointing at it,
jokes that get better, and an opinion now and then.

## Decisions

### 1. The day has a beginning and an end

`runtime/bookends.py` runs every minute while Zach is at the PC. Between 5 and 11 she says a word about the day and
shows it; in the evening (from 21:00, or an hour before the quiet hours) she wraps up and shows tomorrow. Each once a day. Signing in
in the morning is the same word, so then there's no second one. It can be switched off. A brief needs no answer, so silence
after one doesn't count as being ignored.

### 2. A connection has to name what it joins

Once a day she looks at sleep, training, calendar, reminders, habits and weather together. The model must list the facts it joins;
fewer than two and nothing is said. Code gives it what's *unusual* in words ("clearly less than usual"), never the health
numbers, because it's said out loud and someone else may be in the room. It ends in something she can do, so "yes" is enough.
Titles of events are other people's words, so what follows counts as having read something from outside (ADR 0018).

### 3. "What's this?" means what's under the pointer

`desktop_screenshot` can take only what's around the pointer: 1100 by 800 pixels in full sharpness with a red ring
at the spot. A whole screen scaled down is too coarse to read. When the hands are on, the hand counts instead of the mouse. Code
decides this from Zach's words before the model starts, which saves a round. Written, a bare "what's this?" is usually about the
conversation, so there it takes "where I'm pointing", which Ctrl+Alt+Q adds.

### 4. Jokes are learned where memories are

The look at a finished conversation that finds what to remember also says which jokes landed, how many fell flat and
whether Zach was stressed. That costs no extra call. At most six are kept, for 45 days; she may bring one back, turned
a little. After a stressed conversation she leaves them out for twelve hours. Private conversations are never looked at. Settings
shows them, and "Start over" forgets them.

### 5. An opinion, once, and then she does it

A rule in the core prompt: when a known fact speaks against what's asked, one dry line with that fact, in the same breath as doing it.
Never a question, never twice. It must not become another way of asking for permission (ADR 0025).

## Consequences

- Up to six model calls a day more, only while someone's at the PC.
- The learned jokes are words from conversations and live in `thea.prompts`, like protocols and jobs: a new table needs the workbook.
