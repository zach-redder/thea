# Desktop

The desktop app (`apps/desktop`, Tauri 2) does three things:

1. **THEA on your desktop:** her window, a tray icon, native notifications, and
   push-to-talk from any program with **Ctrl+Alt+Space**.
2. **THEA using your desktop:** she opens things, looks at the screen, works with
   files and windows, runs commands, uses the mouse and keyboard, and starts
   Claude Code. The app asks you first about what can't be taken back.
3. **THEA over your desktop:** her orb and what she shows, floating above your windows.

Decisions: [ADR 0006](decisions/0006-tauri-desktop.md),
[ADR 0016](decisions/0016-desktop-bridge-inside-the-app.md),
[ADR 0020](decisions/0020-asking-only-when-it-counts.md),
[ADR 0025](decisions/0025-relaxed-and-a-spoken-yes.md) and
[ADR 0026](decisions/0026-the-hologram.md).

## Using it

1. Build it with `just desktop-build` and run the installer it names
   (`apps/desktop/target/release/bundle/nsis/`).
2. First start asks for her address, her API address (filled in for the usual
   Tailscale setup) and the `THEA_API_TOKEN` from `.env`.
3. Closing the window keeps her in the tray. **Quit** in the tray menu ends
   everything, her access to the PC included. **Let THEA ask to use this PC** in
   the same menu takes only that access away. **Use this PC without asking each
   time**, when switched off, makes it ask about everything.

| Shortcut | Does |
|---|---|
| Hold Ctrl+Alt+Space | Talk; let go to send |
| Tap it | Hands-free; tap again to stop |
| F11 | Full screen, and back |

## The hologram

At rest only the orb is there. Everything else unfolds from it when it matters and folds back by itself.

| You | She |
|---|---|
| Tap the orb | Listens; tap again to stop. The same as in the dashboard |
| Drag it | Stays there, on either screen, also after a restart |
| Point at it | Shows the controls: microphone, type, your day, this computer, your hands, dashboard, hide, mode, and stop while she's busy |
| Drag a panel | Leaves it there until you're done with it |
| Scroll on a panel | Makes it bigger or smaller |
| Throw it off the screen or into the orb, or right-click it | Puts it away |

What shows up: the weather, your agenda, music, your day, tasks, habits, the PC, facts, steps and bars she puts together
herself (`show_on_screen`), reminders and alerts, what she saved or noticed, her words while you talk, and questions that wait for
a yes. While she uses the mouse and keyboard you see where.

- **It follows what she says.** Going through a list or your day, the row she's on lights up.
- **The orb shows how she is.** Calm by day, dim and slow late at night, livelier the longer she thinks, bright when she
  waits for your answer.
- **A protocol is an event.** A wave runs over every screen and the panels fold away, except the ones you placed.

- **It doesn't get in the way.** Clicks go through to your windows except on the orb and the panels. It never takes the
  keyboard, unless you open the chat. It hides while something fills the whole screen, like a game or a film.
- **It stays private.** Windows leaves it out of screenshots, recordings and shared screens, hers included.
- **Off:** hide it from the orb, or **Show the hologram** in the tray menu.
- What it can't do: Windows draws nothing over a program in exclusive full screen, and this is light on a monitor, not in the
  air ([hardware.md](hardware.md#a-hologram-in-the-room)).

How it works: one transparent window over all the screens shows `/hologram` from the web app. The page tells the app which parts
can be touched (`layer_solid`); the app watches the pointer and lets everything else through. What the bridge does arrives
as `act` events, notes as `note`, and what she shows over the live channel. Only this window, only on her own
address, may call those few commands.

### Jobs

When she takes on something long, a panel shows her plan as steps with a progress bar, what she's doing right now and what she
has found. It folds away after a while; an arc around the orb keeps filling. **What she's working on**, beside the orb, brings it back, and the
Today page has them all. **Stop** keeps what there is, **Continue** goes on from there.

### The workshop

"Pull up everything on the kite" spreads it out over both screens: what's on record, what she remembers, the calendar,
reminders, pull requests, files on this PC, and what's connected to it. It works for projects, people, goals and places,
for whole kinds ("my goals"), and for health, wardrobe, home, routines, skills and you. Without a topic it shows all of
that to choose from.

- Grab, throw, scroll to resize, close: like every panel. What you touch comes to the front.
- Press a tile to spread that out instead, a file or pull request to open it, any other line to pull it out on its own.
- Ctrl+Alt+W, the wheel, two hands, or "put it away" close it.

### Pointing

Say "what's this?", "explain this", "fix this" or "translate this" with the mouse on something, or press Ctrl+Alt+Q. She sees just
that part, sharp enough to read small print. With your hands on, she takes what your hand points at. In the chat,
write "what's this, where I'm pointing".

### Keys

They work in every program. Change or clear them under **Keys and mouse** in the tray menu, or in the orb's mode menu.

| Keys | What |
|---|---|
| Ctrl+Alt+Space | Talk to her |
| Ctrl+Alt+X | Stop, whatever she's doing or saying |
| Ctrl+Alt+M | Microphone on or off |
| Ctrl+Alt+C | Type to her |
| Ctrl+Alt+L | Have her look at the screen |
| Ctrl+Alt+Q | "What's this?": explains what's under your pointer |
| Ctrl+Alt+D | Your day |
| Ctrl+Alt+P | This computer |
| Ctrl+Alt+W | Open or put away the workshop |
| Ctrl+Alt+Backspace | Clear her panels |
| Ctrl+Alt+S | Asleep, or awake again |
| Ctrl+Alt+G | Use your hands |
| Ctrl+Alt+H | Show or hide the hologram |
| Ctrl+Alt+T | Open or put away the dashboard |

There's none for yes or no: she can press keys too ([ADR 0027](decisions/0027-keys-a-wheel-and-hands.md)). While she's using the
keyboard only Stop works.

### The wheel

Hold the middle mouse button anywhere and the orb comes to the pointer with its options around it. Move towards one and let go. Letting go in the
middle closes it. Every option keeps its direction, like the hours of a clock, so a hand learns them:

| | |
|---|---|
| 12 | Talk, or stop her |
| 1 | Look at my screen |
| 2 | Your day; says what's next |
| 3 | Tasks; says how many are left for today |
| 4 | Focus: pick a task and a length, and it starts. During a session it says how long is left |
| 5 | Protocols, or end the one that's on |
| 6 | Clear the screen |
| 7 | Workshop |
| 8 | Hands |
| 9 | Dashboard |
| 10 | Type |
| 11 | Microphone |

Clicking and dragging with the middle button work as always. It can be switched off where the keys are.

### Hands

Switched on, the webcam follows your hands and two rings show where they are.

| You | It |
|---|---|
| Pinch quickly | Clicks; twice is a double click |
| Pinch and wait until the ring is dashed, then let go | Right-clicks |
| Pinch or make a fist on the orb, a panel or a window, and move | Carries it until you let go. It leans into the movement |
| Pinch on a [model](#models) and move | Turns it; let go in motion and it spins on. A fist carries it |
| Let go of a window at the top of a screen, a side or a corner | Fills the screen, half of it or a quarter |
| Hold two fingers up and move | Scrolls what's under your hand |
| Do it with both hands | Gets bigger or smaller as you pull them apart. A model comes apart while it grows. Pushed below half its size, a panel becomes a miniature; tap it to get it back |
| Pinch with both hands next to each other, then pull them apart (about two hands wide) | Opens the workshop; pushing them together puts it away |
| Let go of a panel while moving | Throws it: it flies on, bounces off the edge and pushes others aside. Hard enough and it's gone |
| Sweep quickly with a flat hand | Clears the notes in its way. Questions, reminders and urgent ones stay |
| Pinch the orb and let go | The same as tapping it |

A blue hand on the orb means the camera is on. It goes off after three minutes without a hand, and when the hologram hides. The picture
stays in that window: it isn't stored or sent anywhere. A window that
fills the screen is made smaller when you carry it. While she has a question open, a hand can't press anything in her own windows.

Bright, even light helps most: in a dim room the webcam blurs a fast hand.

### Models

Ask her to show you a thing: "show me a V8 engine", "how is a Saturn V built?", "show me my computer". She builds it from simple shapes
and it hangs in the air ([ADR 0036](decisions/0036-things-with-weight.md)). Drag on it to turn it, drag its title to carry it, scroll on it
to take it apart, click a part to read what it is, right-click to put it away. Her models are sketches from what she knows, not blueprints.
The one of your computer shows the real load; what's above 90% glows red.

## How a request travels

```mermaid
sequenceDiagram
    participant Agent as Agent
    participant App as Desktop app
    participant You

    App->>Agent: connects out, token first, then what it can do
    Agent->>App: request: open C:\...\lease.pdf
    App->>App: checks it (policy.rs)
    opt it can't be taken back, or she has read something that could steer her
        App->>You: "Open this file?" + the real path
        You->>App: Allow once, or say yes
    end
    App->>App: does it
    App->>Agent: result
```

- The PC never accepts a connection. Nothing in the app listens on a port.
- The tools (`thea_agent/tools/desktop/`) are offered to the model only while the
  app is connected. Opening it counts from the next thing you say. Closing it
  counts at once: a request then fails.
- A job on the PC gets up to 20 steps instead of 6, on the better model, and
  only the last two screenshots are kept.
- Switch the whole group off in `thea.tools` (`desktop_control`).

## She speaks up by herself

While the app is connected and may use the PC, it tells the agent which window you
are in: the program and the title, when it changes. Once you've stayed with
something for 12 seconds, she may take one quiet look at that window and says something
only when it matters (`runtime/companion.py`, [ADR 0034](decisions/0034-when-it-matters.md)).

- **How much it matters** decides when: urgent at once, helpful from 3 minutes after the last
  remark, an aside from 45.
- **Limits:** the same window again after 4 minutes, 150 looks a day, 12 remarks a day out loud
  (urgent ones go past that). The others show in the conversation and as a notification.
- **The look** is a picture of that one window. It shows nothing on the screen, never asks, and is
  neither stored nor logged. Games, private windows, banking, payment and sign-in pages are left out, by title.
  Switch it off with "Sees what I'm doing"; she then has only the titles.
- **Quiet** while you're talking to her, while a transcript runs, with do not
  disturb on, and in every mode but active. In the quiet hours in `thea.config`
  she shows it and doesn't say it.
- **Kept on the PC:** private browser windows, sign-in and password pages, password
  managers, anything with "bank" in its title. This goes by the title, and a browser
  may not give a private window away there.
- Titles and looks go to Claude with that one question. They aren't stored or logged, and what was
  open during private, asleep or off is never told afterwards.
- After a remark, using the PC in that conversation asks as it does once she has read the
  screen: a title someone else wrote may have led to it.
- **Off:** Settings, "Speaks up by herself".

| Tool | Notes |
|---|---|
| `desktop_open` | A folder, a common document, picture, sound or video, a web page, a Spotify link, a Windows settings page, or an app or Steam game by name: from the Start menu, Steam's libraries, the desktop's shortcuts and registered programs |
| `desktop_read` | Clipboard text, or the title of the window in front |
| `desktop_screenshot` | One screen, scaled to 1280 px. 1 is the main one |
| `desktop_command` | PowerShell, up to 60 s |
| `desktop_files` | List, search, read, write, append, move, copy, new folder, Recycle Bin. A replaced file goes to the Recycle Bin first; move and copy never overwrite |
| `desktop_windows` | List the open windows; focus, minimize, maximize or close one; clear them all away and bring the same ones back |
| `desktop_input` | Up to 10 clicks, keys or texts, placed on the last screenshot |
| `desktop_code` | `claude -p` in a folder. She reports back when it's done; up to an hour. It edits files but can't run commands, so no tests, and the folder's own Claude settings, hooks and MCP servers are ignored |

## Safety

- **The app decides what it asks about**, not the agent. It depends on what she has
  read since you spoke:

  | THEA has read | Asks first |
  |---|---|
  | Nothing | Deleting for good, installing, uploading, publishing, registry and service changes, Shift+Delete, Enter in a chat or mail program |
  | Your screen or your files | Also commands that reach another computer or the web, run something from Downloads, or hide what they do. Saving a program (Python, JavaScript, `package.json` and the like), code inside a command, and Python or Node started in any way that isn't on a short list (`KNOWN_RUN` in `policy.rs`) |
  | Mail, web pages, downloads, or words that may not be yours | **Only when "Relaxed about permission" is off:** also any command that does more than show something, files that can run, the Recycle Bin, unknown web pages, downloaded files, the clipboard, Claude Code. When it's on, the same as the row above |

  Everything else just happens: clicking, typing, searching, opening programs, pages and documents, moving windows
  and files.
- **Typing is judged by where it lands** (`place` in `bridge/src/windows.rs`). In a terminal, a
  code editor, the Start menu, dialogs, folder windows and programs it doesn't know, typed words are judged like a command. Enter in a chat
  or mail program always asks, because it sends.
- **The app can't tell what a click does.** THEA is told to ask before the click that
  sends, posts, buys or deletes, but that is judgment, not a lock.
- The question shows what will happen, resolved: the real path, the app's real
  name, the full command. Text with hidden characters or padding is refused.
- The window doesn't take the keyboard, and Allow works only after a moment, so
  something you were already typing or clicking can't approve it. A long request
  has to be scrolled to its end first.
- Stopping her also stops the mouse and keyboard, before the next step or within
  20 letters. No question is shown while she's using them.
- **She can't answer her own questions.** The app refuses clicks and keys in THEA's own window, in the app or in a
  browser tab, even after a yes. The agent sends no clicks, keys or commands while an approval is waiting, and stops
  the mouse and keyboard when a new one comes up. A command that presses keys or drives windows always asks. A script
  that hides it could still get through, so this is a backstop too.
- Off limits: folders like `.ssh`, `.env` and key files, browser and Windows
  credential stores, network paths, and commands that delete folders, touch
  disks, switch off protection or hide what they do. For files also Windows,
  installed programs, AppData and startup folders. This is a backstop, not a
  sandbox (ADR 0016).
- Every request and its answer is in the audit log (`thea.tool_calls`).
- **You can answer out loud** ("yes", "go ahead", "no"), and she says the question if you were talking in the room. A
  yes counts only when it's nothing but a yes, one thing is waiting, and it isn't someone else's voice. Your own words
  decide that in code (`runtime/answers.py`), never the model.

## Code

| Path | Role |
|---|---|
| `apps/desktop/bridge/src/policy.rs` | What may be asked, and what the question says |
| `apps/desktop/bridge/src/act.rs`, `files.rs`, `windows.rs` | Doing it |
| `apps/desktop/bridge/src/protocol.rs` | The messages, mirroring `thea_contracts/desktop.py` |
| `apps/desktop/src-tauri/src/link.rs` | The connection |
| `apps/desktop/src-tauri/src/ask.rs`, `ui/ask.*` | The question |
| `apps/desktop/src-tauri/src/windows.rs`, `tray.rs` | Windows, tray, push-to-talk |
| `apps/desktop/src-tauri/src/layer.rs` | The hologram's window |
| `apps/web/components/hologram/`, `lib/hologram.ts`, `lib/layer.ts` | What's drawn in it, and where |
| `services/agent/.../tools/views.py`, `cards.py` | What she can show |
| `services/agent/.../channels/desktop.py` | The agent's end |
