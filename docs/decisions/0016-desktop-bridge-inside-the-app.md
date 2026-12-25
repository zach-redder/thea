# 0016: The desktop bridge lives inside the app, not in an MCP sidecar

**Status:** accepted (2026-12-24). Amends [0006](0006-tauri-desktop.md).

## Context

ADR 0006 planned the bridge as a second process: a local MCP server on
`127.0.0.1` that the app starts, with tool calls relayed to it. When it came to
building it, that server had exactly one client, the app that started it. A port
on `127.0.0.1` is also open to every other program on the PC, and to web pages
that try, so it would have needed its own authentication.

## Decision

- The bridge is a Rust crate (`apps/desktop/bridge`) compiled into the app. No
  second process and **no port at all**. The app dials out to the agent's
  WebSocket (`/api/v1/desktop`) and that is the only connection.
- Requests and results are typed messages in `thea-contracts` (`desktop.py`),
  mirrored in Rust, instead of MCP.
- **The PC decides, not the agent.** The app checks every request itself, then
  shows it word for word in its own window and waits. No answer in 90 seconds is
  a no.
- The confirm window is a page bundled with the app and the only one allowed to
  answer. The main window shows the web UI and has no rights in the app, so
  nothing that gets into the web UI can approve anything.
- The token lives in Windows Credential Manager.

## Consequences

- Less to run and less to attack. Quitting the app ends all access to the PC.
- Other MCP clients can't use the bridge. Nothing needs that today.
- The deny list (deleting folders, credential files, encoded commands...) is a
  backstop. It can't recognize every harmful command; reading before saying yes
  is the real protection.
- A Claude Code session edits files in its folder without asking for each one.
  The question before it starts says so. It can't run commands, and the folder's
  own settings and hooks are ignored.
