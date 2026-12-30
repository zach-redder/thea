# 0018: She uses the PC freely, and asks about what can't be taken back

**Status:** accepted (2026-12-24, decided by Zach). Amends [0016](0016-desktop-bridge-inside-the-app.md) and
[0017](0017-acting-without-asking.md).

## Context

On the PC nearly everything asked first. Zach wants "pretty much full access except for seriously destructive
things": mouse and keyboard, the screen, the browser, files, any app. A question for every click makes a job of
ten clicks useless. The risk is text that steers her: a web page on the screen can say "run this".

## Decision

- **What Zach asks for just happens.** Only what's final asks: deleting, installing, uploading, publishing,
  changing the registry or services.
- **The agent tells the app where her words came from** (`caution`), and the app asks more the higher it is:
  - `none`: nothing read since Zach spoke.
  - `screen`: this PC's screen, clipboard or files. She must be able to look and then click, so input stays free.
    What could run code or carry data out asks: commands that do more than show something, unknown addresses,
    the Start menu, files that can run or configure programs. Typing anywhere but into
    a short list of safe programs asks, and what's typed is checked as a whole, not step by step. Every command counts as having read something, and so does a failure.
  - `outside`: mail, web, downloads (copies of them and their names too), a command that fetches, or words that may have been her own voice. Only
    looking is free. An agent that doesn't say counts as this.
- **Files are never lost.** Overwriting and deleting go through the Recycle Bin; moving and copying don't
  overwrite.
- Off limits even with a yes: secrets, Windows and program folders, disks, switching off protection.
- The switch in the tray makes it ask about everything again.

## Consequences

- Something on the screen could still steer her clicks inside a program that's already open and signed in, a
  browser above all. The app can't know that a click means "send". Her instructions say to ask first, Stop ends
  it within a step, and every step is in the audit log. That risk is accepted, not solved.
- Which commands are final is a list of patterns, so it's a backstop, not a sandbox.
- Like in 0017, what was read in earlier turns isn't tracked.
- **Words split over several requests** are judged with everything unsent in that window: joined in any selection, in
  front of it and inside it. Two things get past that. Three or more pieces put together out of order with clicks
  aren't tried, because then every ordinary form would ask. And when there's too much to judge, she asks, and a yes
  makes her forget the older half. Terminals, the Run box and the Start menu ask by themselves whatever is typed.
