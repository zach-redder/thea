# 0037: Her own task list, and focus around a task

**Status:** accepted (0.16.0 for tasks, 0.17.0 for sessions). Extends the "focus" protocol of 0028.

## Context

Zach wants a partner in getting things done: sessions around a task, distractions sent away, the right things opened, help without being
asked. "Focus" was a protocol that dimmed distractions once and then kept her quiet. She had reminders, habits, goals and projects, but no tasks.

## Decision

1. **Tasks live in `thea.tasks`.** Notion and the rest may feed it, and she adds what she finds there without asking. Nothing depends on them.
2. **A daily task isn't a habit.** It has no history and no streak; it comes back on its next day.
3. **A browser extension, not the keyboard.** It knows the address, and can swap exactly one tab and bring it back. Ctrl+W hits whatever is
   in front by the time it arrives, and a window title doesn't say which page it is.
4. **Judged in context.** Rules and earlier rulings first, because they're instant and free; then the fast model, with the tasks.
5. **What a session used is remembered**, as Zach decided. Outside sessions, window titles are still forgotten.
6. **Eye tracking is tried before it's trusted**, and is one signal among several.

## Consequences

- The extension has to be installed by hand once in each browser.
- Pages in private windows aren't seen: browsers keep extensions out of them.
- A wrong call costs a click, because nothing is closed for good.
