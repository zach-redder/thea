# 0021: She talks with other people, and has nothing of Zach's while she does

**Status:** accepted (2026-12-25). Replaces the "polite no" of [0019](0019-knowing-his-voice.md).

## Context

Someone whose voice she didn't know got one refusal a minute and then silence. Zach wants her to talk with them,
just without touching the PC or saying anything personal unless she recognizes Zach's voice. And "can't tell"
counted as Zach, so a guest's short sentence got everything.

## Decision

- **A conversation of its own** (`runtime/guests.py`): its own short prompt (`thea.prompts` row `guest`, else
  `prompts/guest.md`), the fast model, the time of day, and nothing else. No tools, profile, records, memories, account
  news or history. It doesn't go through the turn runner, so there is nothing a guest could talk her into giving away.
- **Nothing is kept.** What a guest says lives in memory for five minutes and isn't saved, learned from, logged or
  shown in the app. Zach's conversations never contain it.
- **Four answers to "whose voice?"** `owner`, `other`, `unclear` (too short or noisy to tell) and none (no voice was
  learned, so everyone is Zach, as before). `unclear` is answered like a guest, but she says she didn't catch who it was.
- **A few words count as Zach's for 15 minutes after Zach's voice was recognized**, unless someone else spoke since.
  It was one minute at first, and she asked Zach to repeat things too often.
  Otherwise "yes" and "louder" would never work.
- **Guests start with her name.** After that they can go on without it while she's talking with them, if it
  sounds meant for her.
- **"Wake up" works from an unclear voice**, since being awake gives nothing away. Asleep or off she says nothing to
  a guest, and a guest can't switch her mode.

## Consequences

- A guest speaking a few words within 15 minutes of Zach, before she has heard their voice properly, passes as Zach.
- A short command out of the blue may get "say that again?". Longer sentences are recognized better.
- Talking with guests costs model and speech credits, so replies are kept to a few sentences.
- Still not a lock: a recording of Zach passes, so approvals still never happen by voice.
