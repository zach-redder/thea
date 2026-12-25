# Desktop

The desktop app (`apps/desktop`, Tauri 2) does two things:

1. **THEA on your desktop:** her window, a tray icon, native notifications, and
   push-to-talk from any program with **Ctrl+Alt+Space**.
2. **THEA using your desktop:** she can ask to open things, look at the screen,
   run a command, use the mouse and keyboard, or start Claude Code. You approve
   each request in the app.

Decisions: [ADR 0006](decisions/0006-tauri-desktop.md) and
[ADR 0016](decisions/0016-desktop-bridge-inside-the-app.md).

## Using it

1. Build it with `just desktop-build` and run the installer it names
   (`apps/desktop/target/release/bundle/nsis/`).
2. First start asks for her address, her API address (filled in for the usual
   Tailscale setup) and the `THEA_API_TOKEN` from `.env`.
3. Closing the window keeps her in the tray. **Quit** in the tray menu ends
   everything, her access to the PC included. **Let THEA ask to use this PC** in
   the same menu takes only that access away.

| Shortcut | Does |
|---|---|
| Hold Ctrl+Alt+Space | Talk; let go to send |
| Tap it | Hands-free; tap again to stop |

## How a request travels

```mermaid
sequenceDiagram
    participant Agent as Agent
    participant App as Desktop app
    participant You

    App->>Agent: connects out, token first, then what it can do
    Agent->>App: request: open C:\...\lease.pdf
    App->>App: checks it (policy.rs)
    App->>You: "Open this file?" + the real path
    You->>App: Allow once
    App->>App: does it
    App->>Agent: result
```

- The PC never accepts a connection. Nothing in the app listens on a port.
- The tools (`thea_agent/tools/desktop/`) are offered to the model only while the
  app is connected. The tool list is chosen again when the prompt cache has gone
  cold (5 minutes of quiet), so opening the app mid-conversation can take that
  long to count. Closing it counts at once: a request then fails.
- Switch the whole group off in `thea.tools` (`desktop_control`).

| Tool | Notes |
|---|---|
| `desktop_open` | A folder, a common document, picture, sound or video, a web page, or an app by its Start menu name |
| `desktop_read` | Clipboard text, or the title of the window in front |
| `desktop_screenshot` | The main screen, scaled to 1280 px |
| `desktop_command` | PowerShell, up to 60 s |
| `desktop_input` | Up to 10 clicks, keys or texts, placed on the last screenshot |
| `desktop_code` | `claude -p` in a folder. She reports back when it's done; up to an hour. It edits files but can't run commands, so no tests, and the folder's own Claude settings, hooks and MCP servers are ignored |

## Safety

- **The app decides what it asks about**, not the agent. Opening a Start menu app,
  a document or a fixed list of well-known pages, and reading the front window's
  title, happen at once. Everything else is asked every time. A switch in the
  app makes it ask about all of it ([ADR 0017](decisions/0017-acting-without-asking.md)).
- The question shows what will happen, resolved: the real path, the app's real
  name, the full command. Text with hidden characters or padding is refused.
- The window doesn't take the keyboard, and Allow works only after a moment, so
  something you were already typing or clicking can't approve it. A long request
  has to be scrolled to its end first.
- Stopping her also stops the mouse and keyboard, before the next step or within
  20 letters. No question is shown while she's using them.
- Off limits: folders like `.ssh`, `.env` and key files, browser and Windows
  credential stores, network paths, and commands that delete folders, touch
  disks, switch off protection or hide what they do. This is a backstop, not a
  sandbox (ADR 0016).
- Every request and its answer is in the audit log (`thea.tool_calls`).
- Approvals are never given by voice.

## Code

| Path | Role |
|---|---|
| `apps/desktop/bridge/src/policy.rs` | What may be asked, and what the question says |
| `apps/desktop/bridge/src/act.rs` | Doing it |
| `apps/desktop/bridge/src/protocol.rs` | The messages, mirroring `thea_contracts/desktop.py` |
| `apps/desktop/src-tauri/src/link.rs` | The connection |
| `apps/desktop/src-tauri/src/ask.rs`, `ui/ask.*` | The question |
| `apps/desktop/src-tauri/src/windows.rs`, `tray.rs` | Windows, tray, push-to-talk |
| `services/agent/.../channels/desktop.py` | The agent's end |
