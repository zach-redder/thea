# 0026: The hologram is one see-through window showing a page of the web app

**Status:** accepted (2026-12-25, asked for by Zach)

## Context

Zach wants THEA to feel like Jarvis: present on the screen outside the dashboard, showing what she does, knows and notices as
light over the desktop, movable by hand, and never as ordinary pop-ups. A real hologram isn't for sale
([hardware.md](../hardware.md#a-hologram-in-the-room)), so the PC's screens are the projector.

## Decision

- **One transparent window over all the screens**, always on top, instead of a window per panel. Panels can then be thrown,
  tied to the orb and moved between screens, and effects can appear anywhere.
- **It shows `/hologram` from the web app**, so the orb, the conversation and the design are the same code as the dashboard. The
  live channel already carries everything to every client.
- **Click-through is decided by the app.** The page reports the rectangles that can be touched, the app compares them with the
  pointer 33 times a second and switches the window between solid and not. It takes the keyboard only for the chat.
- **She sends data, the page draws it.** Tools return a typed view beside their text (`tools/views.py`): weather, agenda, music, or
  a sheet of facts, steps or bars. There's no free-form HTML from the model, so nothing she read can draw its own
  buttons. `show_on_screen` is offered only while a hologram is connected.
- **At rest only the orb.** What isn't needed folds away by itself. What was dragged stays.
- **The page gets a handful of commands and no more**, bound to this window and her own address. Permission questions about the PC stay in
  their own window, drawn by the app, which the page can't touch.
- **Left out of screen captures**, because it can show private things on a shared screen.

## Consequences

- A page over the whole desktop costs something all the time: between half and one processor core on Zach's PC while nothing happens (two
  screens, Ryzen 5 3600), more while panels are up. At rest the orb moves in steps for that reason, and rings that never stop turn in steps
  too. Drawing less often is what helps; the number of panels and the blur matter less.
- Without the web app there's no hologram. The window stays hidden until the page answers.
- She can't see her own hologram in screenshots, and Zach can't take one of it.
- On Linux and macOS the app builds, but passing clicks through is only written for Windows.
