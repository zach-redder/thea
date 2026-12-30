# 0027: Keys, a wheel under the middle mouse button, and hands in front of the webcam

**Status:** accepted (2026-12-25, asked for by Zach)

## Context

With only the hologram on the screen, the important things should be one movement away. Zach asked for shortcuts of their own
choosing, a round menu on the middle mouse button, and moving windows and panels by hand through the webcam.

## Decision

- **Everything goes through one list of actions.** The keys, the wheel and the orb's own controls call the same functions
  in the page, so they can't start to differ.
- **The app owns the keys and the mouse, the page decides what they do.** Shortcuts are registered with Windows; what's taken
  by another program is said so, not silently lost.
- **There's no key for yes or no.** She can press keys herself, so a key that answers her own question would be a way around it. For the
  same reason her own presses don't count, and neither buttons in a question nor the app's own question window can be used by hand.
- **The wheel opens after 220 ms without moving.** A shorter press is passed on as an ordinary middle click, a moving one as a drag. A
  direction is enough: a quick flick picks without looking.
- **Hands are followed on the PC, by the page.** MediaPipe's hand model runs in the hologram's window. A pinch or a fist holds;
  two hands resize. A hand has to be seen open before it can take hold of something.
- **The picture never leaves that window.** It's looked at and forgotten, thirty times a second; nothing is stored, and neither the agent nor
  a model gets it. The library reports usage to Google by default; the page's content security policy lets it reach only THEA,
  which was checked in the browser's log.
- **The camera is on only while Zach has switched it on.** A blue hand on the orb shows it. It goes off by itself after three minutes
  without a hand, and whenever the hologram is hidden. The app refuses the camera
  at any other time and never lets the web view remember a yes.

## Consequences

- By hand, ordinary windows could at first be moved and resized but not clicked in. **Changed in 0.7.0, asked for by Zach:** a pinch that doesn't
  move is a click with the real mouse (a long one a right click), and two fingers up scroll. A hand that scratches a nose can now press something,
  so it still can't press anything in THEA's own windows while she has a question open, and it aims at where the hand was just before it closed.
- A window let go at the edge of a screen snaps there; at an edge where another screen goes on, only after a moment's stay.
- The model file (8 MB) comes from Google at build time and is checked against a fixed hash. Without a connection the build goes on
  and only this feature is missing.
- This isn't the room camera. Seeing the room and remarking on it is Phase 8, in `services/vision`, with rules of its own.
