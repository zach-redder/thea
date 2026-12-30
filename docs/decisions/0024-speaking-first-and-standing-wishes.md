# 0024: What she says first, and wishes that stick

**Status:** accepted, 2026-12-25

## Context

THEA mostly waited to be spoken to, and a correction ("shorter answers") lasted
as long as the conversation did. Zach wants her to bring things up, to come up
with the PC like a ship's computer, and to be told something once.

## Decision

- **Nudges are decided in code, not by the model.** Time to leave, something about
  to start, no run in days: the calendar, the traffic and the watch decide, so
  they cost nothing and can't be made up.
- **Event titles go to the phone and are never spoken.** Whoever sends an invite
  writes its title, and a room can have other people in it.
- **The hello at sign-in is written by the model from facts the code gathered**, once
  per sign-in. `thea.ps1 signed-in` passes on the moment. The PC's boot time won't
  do: with Windows Fast Startup it can be days old.
- **One switch.** "Speaks up by herself" covers remarks, nudges and the hello.
- **Standing wishes are rows in `thea.prompts`** (context `preference`), last in the
  system prompt. A memory is only there when it seems relevant; these always are.
- Saving one needs a yes once outside text was read, so a web page can't slip one in.

## Consequences

- Saving or dropping a wish costs one uncached turn. That is the point of saving it.
- "Leave now" needs a home address on record, and assumes home unless the phone
  says otherwise.
- The run nudge stays quiet until the watch has shown a habit: three runs in 60 days.
- At most 30 wishes, and five spoken nudges a day.
