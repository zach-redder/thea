# 0035: Eyes in the room

**Status:** accepted (0.14.0). Changes invariant 4 in AGENTS.md, and the "no camera in a bedroom" default in ambient-and-home.md:
Zach lives in a studio and decided on 2026-12-27 that she may see it.

## Context

Zach wants her to notice what a person in the room would: that he came in, what he's wearing or carrying, what he's up to, how he
seems, and to say something when it's worth it. Labels alone ("person, backpack") can't do that. A camera stream to the cloud can,
and nobody should want one at home.

## Decision

1. **The PC watches, Claude glances.** `services/vision` looks at the webcam twice a second with a small model on this computer
   (YOLOX-s, Apache 2.0). It knows that somebody is there and which of 80 everyday things are near them, never who it is. Only when
   something changes (came in, other clothes, picked up a bag, got up) does the agent ask for **one still**, cropped to the person,
   and show it to Claude. At most 40 a day, at least 90 seconds apart.
2. **No picture is kept.** It exists in memory until Claude has answered. What stays is a line of text ("grey hoodie, gym bag, seems in
   a hurry"), in Redis, for a day. She uses it in conversation, and Settings shows it with a button to forget it.
3. **Guests: noticed, never sent.** Whatever might be a second person stops all pictures at once, and until a minute after. While
   someone's over she doesn't speak up by herself, and keeps personal things out of her answers unless asked for them. She doesn't
   guess who it is; Zach can say.
4. **Off by default, off with the agent.** Zach switches it on in Settings or by saying "open your eyes". It's off while she's private,
   asleep or off. The agent repeats every 30 seconds that it wants the camera; without that the service lets go of it by itself.
   Screens show an eye while it's on.
5. **Hands come first.** Windows gives a camera to one program. While hand control is on, the service has let go of it.
6. **She remarks under the same rules as elsewhere** (ADR 0034): the fast model looks, the better one confirms, and gaps, a daily limit,
   do-not-disturb and what Zach ignored all count. Never about his body, never a diagnosis. A mood is a guess and treated as one.
7. **A glance also when asked:** "how do I look?" takes a still for that answer, under the same guest rule.

## Consequences

- The webcam on the monitor sees the desk best. A bag by the door needs a camera that sees the door.
- A shape that's mostly skin-colored isn't photographed. A beige shirt can prevent a picture too; that's the right mistake.
- The detector misses people, and a guest it doesn't see is not protected by rule 3. Private mode closes her eyes for certain.
- Watching costs about a twentieth of the PC's processor. The pictures cost cents a day.
