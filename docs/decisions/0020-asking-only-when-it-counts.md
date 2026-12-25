# 0020: On the PC, only what counts asks

**Status:** accepted (2026-12-25, decided by Zach). Amends [0018](0018-full-use-of-the-pc.md).

## Context

0018 let input through freely, but once THEA had looked at the screen, typing anywhere outside a short list of
programs asked, and so did the address bar, the Windows key, unknown addresses and most commands. THEA nearly
always looks first, so nearly everything asked. Zach: click, move the mouse, type, search and open things without
asking, and ask about what truly matters, like deleting something for good.

## Decision

- **Always asks:** deleting, installing, uploading, publishing, registry and services, Shift+Delete, and Enter in a
  chat or mail program, because that sends something to other people.
- **After looking at this PC** (`screen`) commands that aren't on a short list of everyday ones ask as well (showing
  things, building and testing, local git, closing a program), and so does writing a file that can run.
  Clicking, typing, opening programs, pages and files, the clipboard and handing work to Claude Code don't.
- **After reading what others wrote** (`outside`) what could run something or carry something out asks: commands
  that do more than show, unknown addresses, files that can run, the clipboard, Claude Code. Clicking, opening
  programs and well-known pages, windows and ordinary files are free.
- **Typed words are judged by where they land:**
  - A terminal, or a code editor since it has one inside: free only when nothing was read since Zach spoke.
  - The Start menu, Run box, dialogs, folder windows, and any program not on the list of known ones: ordinary
    words and sentences are free; options, paths, file names, program names and what fetches something ask. After
    `outside` any typing does.
  - Browsers, Office and other known programs: they're just words. After `outside` they're still checked for addresses and commands.
- Off limits even with a yes: unchanged. The switch in the tray that makes it ask about everything: unchanged.

## Consequences

- Something on the screen can steer THEA further than before: into opening an unknown page or a file, or
  typing it into a browser. A page's address can carry what THEA read. Accepted by Zach for the sake of an
  assistant that works. Stop ends it within a step and every step is in the audit log.
- Programs that send on Enter are a list. A chat inside a browser looks like any other page, so there it's THEA's
  instructions that say to ask before sending.
