# Tasks and focus

Zach's own task list, and focus sessions around it: she opens what a task needs, keeps him on it, and helps while he works.
Why it's built this way: [ADR 0037](decisions/0037-tasks-and-focus.md).

| Phase | What | State |
|---|---|---|
| 1 | Tasks, daily tasks, habits | built |
| 2 | Focus sessions; off-task tabs and apps | planned |
| 3 | Opening what a task needs | planned |
| 4 | Help while he works; tasks found in connected accounts | planned |
| 5 | Which monitor he's looking at: a test | planned |
| 6 | That as a signal in a session | planned |

## Tasks

`thea.tasks`, and nothing else: she needs no connected app for them.

- A task has a title, and maybe notes, a day it's due, a project, a guess of the minutes, and whether it matters more than others.
- **Daily tasks** repeat on days of the week (`daily`, `weekdays`, `weekends`, `mon, wed`). Checked off, one is back on its next day.
  A day that was missed doesn't pile up. Something to keep a streak of is a habit ([stats-and-dashboard.md](stats-and-dashboard.md)).
- **Order**, everywhere the same: overdue, due today, important, due later, the rest; the oldest first among equals.
  That's also what she suggests from.
- Removing one only hides it. An imported task that was removed or done isn't imported again: `source` and `source_id` say where it's from.
- She has `tasks_list`, `task_add` and `task_update`, and never asks before using them. In the app they're under Tasks and on Today.
- What's due goes into the morning brief, the evening wrap-up, the report at start-up and the workshop of its project.

## Sessions (phase 2)

- One task as a rule, several if he picks several. She suggests, he chooses.
- The browser extension tells the agent the page in front (address and title) during a session. Clear cases are decided by rule and by what he
  ruled before; the rest goes to the fast model together with the tasks. A tutorial for the task is fine, the same site otherwise isn't.
- An off-task tab turns into the task list. Going back, or saying it's fine, brings the page back and is remembered.
- Off-task programs are minimized, never closed: something may be unsaved.
- Which apps, files and pages a session used is kept, for phase 3.

## Help and finding tasks (phase 4)

She adds what she finds in connected accounts by herself and says so. What's in them is other people's words: it becomes the title of a
task, never something she does. From then on `tasks_list` counts as outside text (`ToolSpec.outside`).

## Eyes (phases 5 and 6)

Frames stay in the memory of `services/vision` and go nowhere, not even as the still of [ADR 0035](decisions/0035-eyes-in-the-room.md),
which has its own switch. Phase 6 only starts if the test names the right monitor at least 95% of the time.
