# Architecture Decision Records

Short records of decisions that shape the codebase: what was decided, why, and
what it costs. Add one when a choice would surprise a future reader. Use the
next number, and never rewrite an accepted ADR; supersede it with a new one.

| ADR | Decision |
|---|---|
| [0001](0001-monorepo-layout.md) | One monorepo: `apps/`, `services/`, `packages/` |
| [0002](0002-descriptive-names.md) | Descriptive names in code; body-part names stay as codenames |
| [0003](0003-claude-only-from-agent.md) | Only the agent calls Claude |
| [0004](0004-agent-owns-the-database.md) | The agent imports the DB layer directly; everyone else goes through the agent |
| [0005](0005-voice-stack.md) | Local-first voice stack in its own service |
| [0006](0006-tauri-desktop.md) | Tauri 2 for the desktop app; a local MCP bridge for PC control |
| [0007](0007-tailscale-remote-access.md) | Tailscale for remote access; nothing on the public internet |
| [0008](0008-env-for-secrets-only.md) | `.env` holds secrets only; behavior lives in `thea.config` |
| [0009](0009-integration-credentials.md) | OAuth tokens live in an encrypted DB store, not `.env` |
| [0010](0010-model-routing-and-latency.md) | Tiered model routing for fast, smart responses |
| [0011](0011-native-dev-services.md) | Native Postgres + Garnet for local dev; Docker stays for the server |
| [0012](0012-embeddings-voyage-4-1024.md) | Embeddings are Voyage voyage-4 at 1024 dimensions |
| [0013](0013-tool-loop-and-approvals.md) | Tools are code-defined groups; writes wait for a yes in Redis |
| [0014](0014-voice-in-the-app.md) | Voice in the app rides on plain HTTP and the chat stream |
| [0015](0015-hey-thea-from-transcripts.md) | "Hey THEA" is found in a local transcript, not by a wake-word engine |
| [0016](0016-desktop-bridge-inside-the-app.md) | The desktop bridge lives inside the app, not in an MCP sidecar |
| [0017](0017-acting-without-asking.md) | Harmless, reversible things happen without asking, unless outside text was read |
| [0018](0018-full-use-of-the-pc.md) | She uses the PC freely, and asks about what can't be taken back |
| [0019](0019-knowing-his-voice.md) | She knows Zach's voice from numbers kept on the PC |
| [0020](0020-asking-only-when-it-counts.md) | On the PC, only what counts asks: clicking, typing, searching and opening don't |
| [0021](0021-talking-with-others.md) | She talks with other people, and has nothing of Zach's while she does |
| [0022](0022-garmin-not-strava.md) | Running and health data come from Garmin, not Strava |
| [0023](0023-models-that-think.md) | Sonnet 5.6 and Haiku 5.5: effort instead of temperature, append-only turns |
| [0024](0024-speaking-first-and-standing-wishes.md) | Nudges come from code, the hello from facts, and standing wishes live in the prompt |
| [0025](0025-relaxed-and-a-spoken-yes.md) | A switch for how much she asks, games by name, and a yes can be spoken |
| [0026](0026-the-hologram.md) | The hologram is one see-through window that shows a page of the web app |
| [0027](0027-keys-a-wheel-and-hands.md) | Shortcuts, a menu under the middle mouse button, and hands followed on the PC only |
| [0028](0028-attentive.md) | Knowing who's meant, following up, getting things ready, protocols, learning when to be quiet |
| [0029](0029-how-she-talks.md) | Reacting at once, a tone that fits, panels that follow what she says, a backup voice |
| [0030](0030-jobs-and-the-workshop.md) | Long jobs with visible progress that survive a restart, and a workshop collected by code |
| [0031](0031-both-ends-of-the-day.md) | A morning word and an evening wrap-up, connections, pointing, learned jokes, one opinion |
| [0032](0032-when-her-name-is-needed.md) | When her name is needed, and showing it |
| [0033](0033-offering-a-protocol.md) | She offers the protocol that goes with what he's doing |
| [0034](0034-when-it-matters.md) | She speaks up when it matters: looks at the window, catches him up, learns routines |
| [0035](0035-eyes-in-the-room.md) | She sees him in his room: the PC watches, Claude gets one still on a change, none while a guest is noticed |
| [0036](0036-things-with-weight.md) | Thrown things fly and bounce, models hang in the air and come apart, new gestures |
| [0037](0037-tasks-and-focus.md) | Her own task list, and focus sessions around a task |
| [0038](0038-reading-the-open-page.md) | Reading the page that's open |
