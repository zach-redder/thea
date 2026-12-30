# 0034: She speaks up when it matters, not at random

**Status:** accepted (0.13.0). Changes parts of 0028, 0029, 0031 and 0033.

## Context

Zach used her for a while and said: remarks felt random and scheduled, "uhm" and "on it" felt forced, she often didn't answer while
awake, notifications never came, coming back to the PC brought no update, and there were too many protocols.

## Decision

1. **She looks into the window, not just at its title.** Once Zach has stayed in a window for 12 seconds, the app may send one picture of
   that window. The fast model says whether anything in it is urgent, helpful, an aside or nothing; the better model confirms before
   she speaks. Urgent things don't wait. Helpful ones keep 3 minutes from the last remark, asides 45. At most 150 looks and 12 spoken
   remarks a day; urgent goes past the second limit.
2. **A look is quiet and forgotten.** It never asks, shows nothing, and doesn't change what her clicks are measured by. The app itself
   leaves out private windows, password managers, banking and sign-in pages (by title, so best effort) and games. The picture goes to
   Claude, and is neither stored nor logged. "Sees what I'm doing" in Settings turns it off.
3. **Nothing comes at random any more.** The "something occurred to me" moments are gone.
4. **Catching up.** An hour or more without a sign of Zach is an absence. Being back means using the PC, talking to her, or the phone
   saying "home". Then the lights come up if all are off, softly in quiet hours, and she says what was missed: finished jobs, reminders,
   the calendar, mail from people, accounts that dropped off. If Zach speaks first, it goes into that answer. It's measured by the gap,
   because a PC going to sleep tells nobody.
5. **Routines.** The same protocol, music, lamp or app on three days of the last fourteen, within 45 minutes of now, is a routine. She
   asks, and a yes does it. Bedtime is learned from when she's put to sleep, and asked about 50 minutes ahead. No model is involved, and
   three untaken in a row end it, like every offer.
6. **No filler.** Nothing is said by rule at the start of an answer. If looking something up takes longer than 0.9 s and she hasn't
   said anything, she says what she's checking.
7. **Unclear isn't ignored.** When the voice is unsure or someone else spoke, the sentence still goes to the judge (ADR 0028)
   instead of being dropped. A voice that's only probably Zach's counts as theirs when nobody else has spoken for ten minutes. The log
   says why something was let pass, never what was said.
8. **Notifications.** Apple's push service failed a certificate check in Python's default store; certifi's is used now. A device
   that didn't take a message is tried again for up to ten minutes. She has a tool to send one when Zach asks.
9. **Five protocols** come with her: movie night, focus, game time, wind down, I'm home.

## Consequences

- Looks cost a fraction of a cent each; the daily limit keeps them to cents.
- What's in a window may be written to steer her. She has no tools during a look, and a yes to such a remark counts as outside text.
- With the PC asleep nothing runs, so an arrival is noticed only once it's awake. A home server changes that.
- Routines need a few days of use before the first question.
