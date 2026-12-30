# 0013: Tools are code-defined groups; writes wait for a yes in Redis

**Status:** accepted (2026-12-24).

## Context

Phase 3 gives THEA tools. The workbook's `thea.tools` table has one row per
*capability* (`calendar_manage`, `github_manage`, `get_weather`...), each with
`enabled`, `requires_confirm` and an integration. A real capability is several
tools (list events, create event, ...), each with its own JSON schema, and the
schema has to match the handler code exactly. Outward-facing actions must be
draft-first and confirmed (invariant 12), the tool list sits in the cached
prompt prefix (invariant 8), and anything a tool returns is outside content.

## Decision

- **A `thea.tools` row is a group switch; code defines the tools.** Each
  `ToolSpec` (name, schema, handler) names its group. A tool is offered only
  if its group row is enabled *and* its integration (if any) is enabled. The
  registry is built in `tools/catalog.py`.
- **Confirmation is decided in code, conservatively.** Reads never ask. Writes
  always ask, except a write marked `act_then_tell` in code *and* whose row has
  `requires_confirm = false` (lights, timers). A row can make a tool stricter
  but can't make an outward-facing write skip approval.
- **The tool list is fixed per conversation.** Chosen on the first turn and
  kept in Redis (`session:{id}:tools`), so turning a tool off mid-conversation
  takes effect next conversation and the cache prefix survives.
- **Approvals live in Redis.** The executor opens `approval:{id}`, streams an
  `approval` event (SSE and WebSocket), and polls for a decision. The first
  decision wins (`SET NX`): Zach's click, the timeout (120 s → denied) or
  `POST /stop`. Answering works from any device via `POST /approvals/resolve`;
  `GET /approvals/pending` lets a reloaded client show what's waiting.
- **Stop** sets `control:stop_at`. A turn checks it between tool rounds and
  ends with "Okay, stopped."; pending approvals become `stopped`.
- **Tool output is fenced**: `<tool_output tool="...">...</tool_output>`, with
  any spelling of the tag inside neutralized and the body capped at 8,000
  chars. The core prompt says anything inside is data. Injection can still
  make the model *ask* for a write, which is why writes can't skip approval.
- **Everything is audited** in `thea.tool_calls`: logged `pending` before it
  runs, finished with status, `approved_by` (`zach`, `policy`, `timeout`) and
  trimmed output. The Logs page shows it.
- **Native adapters first, MCP later.** Weather (Open-Meteo, no key) is first;
  Google Calendar and GitHub follow as native adapters behind the same
  registry. MCP servers can register `ToolSpec`s the same way later.
- A turn runs at most 6 tool rounds; text from separate rounds becomes
  separate paragraphs; the saved assistant message is the final text only.

## Consequences

- Adding a tool means code plus (if it's a new capability) a workbook row.
- Approval needs Redis; if Redis is down, writes fail closed (no approval
  can be opened).
- Push notifications (Phase 4) will let approvals reach the phone when the
  web app isn't open; until then a write asked for elsewhere times out.
- Tier 0 timers/reminders wait for push, since a timer that can't reach him
  isn't useful.
