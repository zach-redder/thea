# 0036: Things with weight, and models in the air

**Status:** accepted (2026-12-27, asked for by Zach)

## Context

Zach likes throwing panels around, but it doesn't feel complete: he wants to handle notifications and holographic models with his hands
like Tony Stark does. Until now a thrown panel slid to a stop with a fixed animation, all panels were flat, and a fast throw was often lost
because the webcam loses a hand that moves fast.

## Decisions

### 1. What's thrown flies

`lib/flight.ts` works out every step: what's thrown keeps its speed and slows down, bounces softly off the outer edge of the screens,
pushes other panels aside, and can be caught in the air. Thrown hard enough to end up off every screen it's gone, as before. While it moves it
leans into the movement. With reduced motion switched on in Windows it goes straight to where it would have ended up.

### 2. Models are made of simple shapes, and THEA builds them herself

`show_model` lets her put up a model of nearly anything: up to 24 parts (box, cylinder, cone, ball, ring), each with a name, a size, a place
and if she likes a line about it. A part can be repeated around the axis, so a turbine with thirty blades is one part. It's data, never
code: the page draws it (`lib/model.ts`), so nothing she writes runs. `what: pc` is Zach's own computer with its real load, built by the page.

No 3D library: light adds up in a hologram, so nothing has to be sorted or hidden, and what's left is a page of arithmetic that can be tested
without a browser.

### 3. One movement takes a model apart

Pulling with two hands (or the mouse wheel) makes everything bigger. A model also opens up while it grows: its parts move
apart and get their names. Pushing together closes it again. No separate mode to remember.

### 4. A pinch turns, a fist carries

On a model a pinch (or dragging with the mouse) turns it, and let go in motion it spins on. A fist, or the title, carries it. Elsewhere
both carry, as before. A fist never clicks.

### 5. A flat hand sweeps notes away

A quick sweep with a flat hand takes along the notes it passes. Only what would fold away by itself: never a question, a reminder, an urgent
note, the chat, or something Zach put somewhere.

### 6. Small

Pushed together below half its size, a panel shrinks to a miniature that keeps its place. A tap brings it back.

### 7. Better eyes for the hands

The webcam is asked for 1280×720 and up to 60 pictures a second instead of 640×480 and 30 (a C920 gives 30). A hand lost in the middle of a
fast movement counts as a throw, at the speed it had when last seen.

## Consequences

- A webcam still blurs fast hands in dim light. A dedicated tracker with infrared cameras would be the next step
  ([hardware.md](../hardware.md#hands)); the gestures wouldn't change, only where the points of the hand come from.
- A model with many parts takes her some seconds to think up.
