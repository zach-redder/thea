# 0032: When her name is needed, and showing it

**Status:** accepted (0.11.0)

## Context

Awake, she's supposed to answer Zach without "Hey THEA". Two things quietly turned that off: another program using the
microphone (Discord, a game's voice chat), and not knowing Zach's voice, because it was never taught or was forgotten.
Nothing on the screen said so, so she just seemed deaf.

## Decision

1. **What only an assistant can do never needs her name**: music, lights, timers and reminders, opening a known app,
   the time, the weather, the calendar. A strict list in the voice service (`for_an_assistant`), so nothing is sent
   anywhere to find out. It counts on a call and before she knows his voice, but not for someone who is recognized as
   another person, nor right after one when the voice can't be told. "Only when I say her name" still turns it off.
2. **She shows why.** `RoomStatus.needs_name` is `setting`, `call` or `voice`. The hologram says it under the orb when it
   begins and whenever the pointer is on the orb; the dashboard says it by the listening switch.
3. **Other sentences on a call still need her name.** Finding out whether they're for her would take the model, and
   then half of a talk with friends would leave this computer. That's Zach's to decide, not ours.

## Consequences

- A friend's "what time is it" out of the speakers can get an answer while she doesn't know Zach's voice.
- The list has to be kept strict: "play the objective" and "open the door" belong to the game.
