# 0030: Long jobs with visible progress, and a workshop that spreads out everything about one thing

**Status:** accepted (0.9.0)

## Context

Harder work went to a helper: 15 minutes at most, nothing to see but a dot, and lost when the service restarted. And
what THEA knows about a project lies in eight places (records, memories, calendar, GitHub, files, reminders...), one page or
one question each.

## Decisions

### 1. A job says how far it is

`runtime/jobs.py` replaces the helpers. A job is still the same THEA with the same tools in a turn of its own, for up to an
hour. Its first act is a plan of three to seven steps (`job_progress`), then it ticks them off and notes what it finds. The
screen shows exactly that. The bar counts steps the model says are done; it's not an estimate of time, and it doesn't pretend
to be.

### 2. A job survives a restart

Jobs are kept as JSON in `thea.prompts` under their own context, like protocols: Garnet only lives in memory, and a new table
needs the workbook. After a restart a job goes on with its plan and notes, told to check before doing anything twice. The
notes may be other people's words, so from then on it's treated as having read outside text. After four tries it's given up.
Nothing from a private conversation is written down, so such a job ends with the service.

### 3. "Tell me tonight" holds the report back

The work starts at once; the report waits for the time that was asked for. If she's switched off or the conversation has ended by
then, it goes into the one that's going on. "Stop" pauses jobs: what they have is kept, and Continue goes on from there.

### 4. The workshop is collected by code, not by the model

`runtime/workshop.py` finds what's meant and gathers the panels itself, so it opens in the time of a database query instead of
several model turns, and costs nothing. Accounts and files follow as they answer; one that doesn't answer is left out.
The same view works for a project, a person, a goal, a place, a whole kind of record, and areas (health, wardrobe, home).
The model only hears which panels are up. If it needs what's in them it uses its own tools, with their own rules.

### 5. What can be opened from it is what's on it

A file or pull request in the workshop carries a handle, and only handles of the workshop that's up can be opened. So the endpoint
can't be used to open anything else on the PC. Results from download folders aren't listed at all, as in
[ADR 0028](0028-attentive.md).

## Consequences

- A job can use up to 80 rounds of the default model. At most four run at once, and she's told to do quick things herself.
- Finances aren't in the workshop, as everywhere else in the records. Health is, as numbers on Zach's own screen only.
- The two-handed pull that opens the workshop has to start with both pinches close together. Apart, it still resizes a window.
