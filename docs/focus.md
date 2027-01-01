# Tasks and focus

Zach's own task list, and focus sessions around it: she opens what a task needs, keeps him on it, and helps while he works.
Why it's built this way: [ADR 0037](decisions/0037-tasks-and-focus.md).

| Phase | What | State |
|---|---|---|
| 1 | Tasks, daily tasks, habits | built |
| 2 | Focus sessions; off-task tabs and apps | built |
| 3 | Opening what a task needs | built |
| 4 | Help while he works; tasks found in connected accounts | built |
| 5 | Which monitor he's looking at: a test | ready to run |
| 6 | That as a signal in a session | planned |

## Tasks

`thea.tasks`, and nothing else: she needs no connected app for them.

- A new task is for today unless Zach says another day, that it comes back, or that it can wait. Both in the app and when told.
  The page shows today first; everything else is under "Saved for later", one press from today.
- A task has a title, and maybe notes, a day it's due, a project, a guess of the minutes, and whether it matters more than others.
- **Daily tasks** repeat on days of the week (`daily`, `weekdays`, `weekends`, `mon, wed`). Checked off, one is back on its next day.
  A day that was missed doesn't pile up. Something to keep a streak of is a habit ([stats-and-dashboard.md](stats-and-dashboard.md)).
- **Order**, everywhere the same: overdue, due today, important, due later, the rest; the oldest first among equals.
  That's also what she suggests from.
- Removing one only hides it. An imported task that was removed or done isn't imported again: `source` and `source_id` say where it's from.
- She has `tasks_list`, `task_add` and `task_update`, and never asks before using them. In the app they're under Tasks and on Today.
- What's due goes into the morning brief, the evening wrap-up, the report at start-up and the workshop of its project.

## Sessions

"Focus on the introduction for 50 minutes", "let's focus" (she takes what presses most), or Focus next to a task in the app. One task as a
rule, up to five if he picks several; naming one that isn't on the list puts it there. Code: `focus/session.py`.

- **It goes with the "focus" protocol.** Starting or ending one does the same to the other. It isn't ended by which program he's in.
- **It ends** when he says so (not a [hardcore](#hardcore) one), when its tasks are done, when the time is up, or after four hours. It survives a restart.
- **What's in front** comes from the browser extension (address and title of the page) and from the desktop app (the program, also when no
  extension is connected). Neither is judged outside a session.

### What doesn't belong

In this order; the first that knows decides:

1. Said fine in this session, or its site allowed for good, or that same page ruled fine before.
2. Judged earlier in this session.
3. Rules (`focus/relevance.py`). Searching, documents, code, mail, signing in and paying stay. Front pages that are feeds, streaming and games
   go at once, unless a task names them.
4. The fast model, with the tasks, their notes and Zach's last rulings, after two seconds on the page. At most 400 a day.

In doubt, without an answer or in private mode, it stays. A tutorial for the task is fine; the same site otherwise isn't.

| What | Goes out of the way by |
|---|---|
| A page | Turning into the task list, in the same tab |
| A program | Being minimized, with a note. Never closed: something may be unsaved |
| A page, without the extension | A note only, as other tabs in the window may be for work |

**When she's wrong:** Back, "It's for the task" on the page, "that was fine", or the button in the app. That page is then fine for good (a feed
only for this session) and she learns from it. "Always allow this site" is for good. "This isn't for the task" sends what's in front away.

### The browser extension

`apps/browser`, plain JavaScript without a build, for Comet, Chrome, Edge and the like. To install: open the browser's extensions page, turn
on developer mode, Load unpacked, pick the folder. It pairs by itself once THEA's page is open in that browser (`http://localhost:3000`), or
with the token pasted into its popup. After an update of THEA: press reload on the extensions page, or restart the browser.

It dials out to the agent on this PC, says which page is in front only while a session is on, reads a page only when THEA asks
([ADR 0038](decisions/0038-reading-the-open-page.md)), and does nothing to one but swap it for the list. Private windows are never reported. The token is kept where pages can't read it.

### Opening what it needs

When a session starts, or a task joins it (`focus/workspace.py`), at most five things:

1. **Used before for the same task** for a minute or more: opened at once, the most used first. A daily task gets its workspace every day.
2. **Otherwise the fast model picks**, by number, from what earlier sessions were spent in (120 days, the same project first) and from
   files and folders with the task's words in their name.
3. **With nothing to go by it guesses**: a program, a tool's front page or a search. It then sees only Zach's own words. A task that came from
   an account opens its own page there instead, and is never guessed for.

Pages open in the browser he used last, unless they're open already; programs that are open are left alone. A note says what was opened.
What she opened counts as fine. Off with Settings, "gets things ready".

### Working alongside

What she'd otherwise remark on by herself stays quiet in a session, except what moves the task forward: the answer to what he's stuck on, a
mistake in what he's making, a step he'll need (`runtime/companion.py`, `prompts/companion_focus.md`). It shows as a short note over whatever
is open, never out loud, at most every five minutes unless it's urgent. She goes by a picture of the window and, in a browser, the text of the
page. "Not now" stops it for an hour; Settings, "sees what I'm doing", for good.

"What does this page say about ..." works any time: `page_read`.

### Hardcore

"Lock me in on the essay for an hour", or Hardcore next to the length in the app. Then it's over when the time is up or the task is really done,
and by nothing else he does in THEA (`focus/session.py`, `_hold` and `_guard`; `focus/proof.py`).

- **No way out:** ending it by button, voice, browser or another protocol; starting another session; removing the task or changing what it is.
  Feeds, streaming and games can't be called fine, and no site can be allowed for good. It survives a restart.
- **It always has an end:** the length he gives, or the task's guess, or 50 minutes. Four hours at most.
- **Checking a task off is looked at first** by the default model (`proof.md`), with: the time in this and earlier sessions against the guess; where it
  went; distractions and what was brought back; the page and the window as last seen; what's on the calendar; what he says he did. "Not yet"
  comes with what's missing. Telling her what he did gets another look at once, otherwise it's one a minute, 20 a session.
- **What leaves no trace** (a call, a book, paper) is judged by the time and what he says.
- **An appointment opens it:** ten minutes before one, or once one that began after the session is running, he can end it. All-day, declined and
  "free" ones don't count.
- **Without the model** half the guessed time is enough (30 minutes without a guess).
- The last look (three pages, one picture, once a minute) is only in memory, and gone when the session ends. Both need "sees what I'm doing" on; switching
  that off, or private mode on, forgets them, at the next look or check at the latest.
- It holds THEA, not the PC: quitting her, removing the extension, switching her off or private mode always work. In private mode nothing is
  looked at and time alone decides. A task finished in the account it came from is done here too.

### What's kept

`thea.focus_sessions`, `thea.focus_uses` (programs and pages with the seconds in them; what was sent away isn't in it) and
`thea.focus_rulings`. Nothing in private mode.

## Finding tasks

She puts what she finds on the list by herself and says so in a note (not during a session). Code: `focus/finding.py`, `focus/sources.py`.

| Where | What counts | How often |
|---|---|---|
| Notion | Rows that aren't finished, in databases with a status or a "Done" box that are about tasks or have a date; unchecked boxes on pages | 15 min |
| GitHub | Issues assigned to him, pull requests waiting for his review | 15 min |
| Gmail | What a mail asks him to do, beyond a reply | 15 min |
| Obsidian | Unchecked boxes in the notes of any vault on the PC, up to 50 notes | Hourly |
| The open page | His assignments, board or to-do list, if the title says that's what it is and he stays on it (needs the extension) | Once in 12 h a page |

- **Only what's alive.** In Notion and GitHub: touched in the last 30 days, or due. At most 25 from one place at a time.
- **Once.** What was removed or done here doesn't come back. What's finished over there is checked off here; nothing is written back.
- **Mail and pages are read by the fast model**, 80 texts a day at most, without tools: the worst a text can do is become the title of a task.
- **Titles from outside are other people's words.** After reading a list with one in it she's as careful as after a web page (`mark_outside`).
- Off with Settings, "finds my tasks", in private mode, or by switching the account's tools off.

## Eyes (phases 5 and 6)

Frames stay in the memory of `services/vision` and go nowhere, not even as the still of [ADR 0035](decisions/0035-eyes-in-the-room.md),
which has its own switch. Phase 6 only starts if the test names the right monitor at least 95% of the time.

The test, about four minutes (`just try-gaze`, or):

    uv run --no-sync --with mediapipe==0.10.21 python services/vision/scripts/try_gaze.py

- Dots on both monitors: sitting as usual, moved left, moved right. Then the phone, keyboard and desk. That's the calibration. Then 20 dots as
  usual, 20 sitting differently, and away again. It says how often it was right, by half seconds, and where it was wrong.
- `thea_vision/gaze.py` learns the place on the desktop from where the head is, where it points, and the irises. Without moving
  during calibration it can't tell what leaning does: on a simulated person that was 83% right after a shift, with it over 95%.
- **MediaPipe stays at 0.10.21.** From 1.x on, the Python package reports its use to Google and has no switch for it.
- **First run (2026-12-29): not good enough.** 18 and 19 of 20 dots, 85% and 95% of the half seconds, and "away" never noticed. The camera gave
  only ten pictures a second (every other one was skipped, and uncompressed 720p is slow), and away was only guessed from the distance to
  the monitors. Now it takes every picture, compressed, and away is learned. The new version is only tested on a simulated person.
