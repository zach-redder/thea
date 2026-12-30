# 0025: Relaxed by choice, and a yes can be spoken

**Status:** accepted (2026-12-25, decided by Zach). Amends [0013](0013-tool-loop-and-approvals.md),
[0017](0017-acting-without-asking.md), [0020](0020-asking-only-when-it-counts.md) and
[0021](0021-talking-with-others.md).

## Context

THEA still asked about too much. Every question in the audit log came from the PC, mostly for starting a game: Steam
isn't in the Start menu, so `desktop_open` failed, `steam://` links were refused, and the command she fell back on wasn't on
the short everyday list. She even asked before going to sleep. And a question could only be answered by clicking.

## Decision

- **Commands ask for what they do, not for being unlisted.** After looking at the PC only these ask: what can't be
  undone, reaches another computer or the web, runs something from Downloads, or hides what it does. Typing where words can run
  is judged the same way, and so is what she writes into a script, so a command can't get through by way of a file. Making
  a shortcut or turning a document into a script asks. The Recycle Bin asks only in careful mode after outside text, since it can be undone.
- **Opening is its own thing.** Apps and games are found by name in the Start menu, Steam's libraries, on the desktop and
  among registered programs. Links that can only bring up a program (`steam://rungameid/N`, `spotify:`, `ms-settings:`) are
  allowed; any that could pass arguments along are not.
- **A switch, "Relaxed about permission".** On: mail, messages and web pages she read don't make her ask more; the
  PC treats them like its own screen. Off: the stricter rules of 0017 and 0020 after such text. It's the
  `requires_confirm` of the `desktop_control` row, so no new column; a missing row or a fresh seed means careful.
- **A yes or no can be said or typed.** `runtime/answers.py` matches the whole message against a short list of phrases
  before any turn starts. The model is never involved.
  - No counts from anyone. Yes doesn't count from another voice, from one she can't place, or when it may be her own. When it may have
    been said to someone else, she asks whether it was for her.
  - Nor when several things wait, or when the question came up less than a second ago.
  - `home_secure` needs a voice she recognises, or a tap.
  - The desktop app says when a question is on screen and takes the answer over its own socket, for that one question.
- Always asks, switch or not: sending to people, money, locks, installing, publishing, deleting for good.

## Consequences

- When relaxed, a mail or web page that tries to steer her has more room: it could get her to open an unknown page, whose
  address can carry something out, or to change files or run local commands. What reaches the web by command, sends or destroys still asks.
  Stop and the audit log are what's left for the rest. Zach chose this; the switch takes it back.
- Before, only a click on the PC could approve something on the PC. Now whoever holds the API token can, too, so the
  token is worth more.
- **Program code isn't read (added in 0.4.3).** A list of bad names in Python or JavaScript was got past every time it was made longer. So
  after she has read something, writing a program asks, and an interpreter runs freely only in a few exact forms.
- For everything else the patterns are a list of what's known to reach out or hide, so something new can get past them. A list of what's
  allowed would be safer, and is what asked about everything. It's a backstop, as in 0016, not a sandbox.
- In the app's own hands-free mode nobody checks whose voice it is, as with everything else said there. Whoever is next to
  that device could say yes; locks still need a tap.
- A recording of Zach's voice could say yes. Locks have the same weakness; ordinary doors don't depend on her yet.
