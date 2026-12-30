# 0017: Harmless and reversible things happen without asking

**Status:** accepted (2026-12-24, decided by Zach). Amends [0013](0013-tool-loop-and-approvals.md) and
[0016](0016-desktop-bridge-inside-the-app.md).

## Context

Every write asked first. Zach wants her to switch lights and music without asking, and to do "mostly
non-destructive and some changing things on her own". The reason writes ask is that text she reads can try to
steer her, so the question is which writes are harmless even then.

## Decision

- More writes are marked `act_then_tell` in code: events on Zach's own calendar, new Notion pages and Drive
  files. Their `thea.tools` rows, and those for email, home and Spotify, have `requires_confirm = false`. A row
  set back to true makes them ask again.
- Sending, posting, deleting, money and locks aren't marked, so no row can make them silent.
- **Tools declare where their text comes from.** `outside=True` means other people may have written it. Once one
  has run in a turn, writes marked `wary` (calendar, Notion, Drive, drafts, memories, records) ask for the rest
  of that turn. Lights, music and reminders aren't wary: the worst case is a nuisance.
- **On the PC, the app still decides.** It opens Start menu apps, documents and well-known pages by itself, and
  reads the front window's title. A web address can carry data out, so only the front page of a site, a search on
  Google or YouTube, and pages on a short list of hosts are free. Everything else is shown first. A switch in the
  app's settings makes it ask about all of it.
- The app says whether it asked, so the log is honest about who approved.

## Consequences

- An injected instruction can still open an app or play music. It can't send, delete, spend or unlock.
- "Read that email and put it on my calendar" shows a card, though "put lunch on my calendar" doesn't.
- What she read in *earlier* turns isn't tracked; only her own reply to it is carried forward.
