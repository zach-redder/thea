# Ambient presence and the home

Requirements covered: microphones through the house with a wake word,
understanding *when Zach is talking to her* without one, cameras, controlling
lights and other electronics, and picking up on things "randomly" (she
notices and connects). The pipeline mechanics are in
[voice-pipeline.md](voice-pipeline.md); this doc covers the behavior.

> **Status:** "Hey THEA" works in one room, and home control works against a
> pretend house. Understanding speech meant for her without her name, cameras and
> noticing are designed, not built (Phase 8). What to do when hardware arrives:
> [hardware.md](hardware.md).

## Three ways she gets activated

| Mode | Trigger | Behavior |
|---|---|---|
| **Explicit** | Wake word ("Hey THEA") or push-to-talk in an app | Always responds |
| **Implicit (addressed)** | No wake word, but it's clearly directed at her | Responds, quietly confident |
| **Passive (notice)** | Not directed at her, but worth noticing | Doesn't speak; may note a memory or queue a reminder |

The hard part is the middle one. Everything else is a gate.

## Understanding when he's talking to her

A cascade, cheapest signals first. Each stage can decide, defer or discard.

1. **Is it speech, and is it Zach?** VAD, then speaker ID against the
   voice he taught her ([ADR 0019](decisions/0019-knowing-his-voice.md), built). Other
   voices are *guests*: she talks with them but does nothing for them and says nothing of his
   ([ADR 0021](decisions/0021-talking-with-others.md)). Going private by herself isn't built.
2. **Is there a wake word?** If yes → explicit.
3. **Zach's own voice, awake.** When speaker ID is sure it's him, no wake word is
   needed (built). The model can still decide it wasn't for her (`PASS`), and then nothing is kept.
4. **Conversation window.** For 12 s after she speaks in a room, a
   follow-up needs no wake word. Passing words ("okay", "hello") don't count.
5. **Is another program using the microphone?** (`services/voice` `input/calls.py`, built.) Then he's probably on a
   call, and only her name counts.
6. **Semantic classifier** (`runtime/addressed.py`, built). A sentence in his voice that isn't clearly for her goes to
   the fast model, which says how likely it was. Obvious muttering never gets that far. At most 150 a day.

Not built: loudness and direction, whether the TV is on, where a camera sees him facing.

The bar for step 6 moves. "I wasn't talking to you" raises it (and takes the turn back out of the conversation);
having to repeat something with her name lowers it. Only counts are kept ([ADR 0028](decisions/0028-attentive.md)).
"Only when I say her name" in Settings switches 3 to 6 off.

### Safeguards
- A visible/audible **state**: the orb in the web app, an LED on the mic
  hardware, and a spoken "I'm listening" setting.
- **Mute everywhere** with one phrase or button (`is_listening=false`), and a
  physical mute on the mic arrays.
- Calls, meetings and guests default to *not captured*.

## Randomly picking up on things

"Notice" behavior should feel like attentiveness, not surveillance.

- **Ambient mentions → memory.** Only when addressed or when Zach states a
  durable fact in her hearing and is alone ("I need to renew my passport
  before March"). Stored as a candidate memory, confirmed lightly later
  ("Want me to set a reminder for the passport?").
- **Cross-signal connections.** She correlates calendar, location, habits and
  home state: "You've been at the desk since 8 and haven't eaten."
- **Event-driven.** Doorbell, a package, a person at the door
  (vision) → decides if it's worth saying.
- All of this passes the **worth-interrupting?** gate in
  [agent-runtime.md](agent-runtime.md#proactivity). Noticing is cheap, but
  speaking is rationed.

## Microphones

- **One far-field USB mic array per room** (ReSpeaker-class; beamforming, echo
  cancellation, an LED ring). Start with one room.
- **Always-on cheap, expensive on demand:** VAD runs continuously; only speech is
  transcribed, on this machine, and her name is looked for in the words
  ([ADR 0015](decisions/0015-hey-thea-from-transcripts.md)). The rest is dropped.
- **No audio storage.** A few seconds in RAM so the words before the wake word
  aren't lost. Nothing is recorded to disk.
- **Self-trigger suppression:** while THEA is speaking in a room, that room's
  wake-word detector is gated (or uses acoustic echo cancellation).
- **Phone as a mic:** the PWA/Shortcuts path is the "mic" when he's away.

## Cameras

The webcam on the PC, since 0.14.0 ([ADR 0035](decisions/0035-eyes-in-the-room.md)). Off until Zach says "open your eyes" or flips the
switch in Settings.

- **The PC watches** (`services/vision`): a small model finds people and everyday things twice a second. `scene.py` turns that into
  labels: came, left, company, alone, changed, holding, moved.
- **Claude glances** (`runtime/eyes.py`): on a change, one still of him alone. It says in a few words what he's doing, wearing, carrying
  and how he seems, and whether it's worth a remark. At most 40 a day. The still is gone afterwards; the words stay a day.
- **Someone else there:** no stills, no remarks out of the blue, nothing personal in answers.
- **What it feeds:** conversation, remarks, catching him up when he walks in, "how do I look?".
- **Closed** while she's private, asleep or off, and while hand control has the webcam. A blue eye on the orb and next to her status
  means the camera is on.

Not built: more than one camera, network cameras (RTSP), packages at the door, "where did I leave my keys".

## Presence model

Presence is derived, not detected by one sensor:

```
mic activity + speaker ID + camera person-events + phone location/Wi-Fi + Home Assistant occupancy
                         │
                   fuse in the agent ──▶ presence: {room, confidence, since}  (Redis, 15 min TTL)
```

Presence drives:
- **Where speech comes out** (`SpeakCommand.rooms` defaults to the current
  room).
- **Context** ("you're in the kitchen").
- **Automation** ("goodnight" turns off the downstairs).
- **Whether it's okay to speak at all** (asleep, in a meeting).

## Controlling the home

`services/home` executes; the **agent** decides. Home Assistant is the hub, so
every protocol (Zigbee, Z-Wave, Matter, Wi-Fi, cloud) is HA's problem and
THEA gets one clean API.

| Domain | Examples | Autonomy |
|---|---|---|
| Lighting | on/off, brightness, color, scenes | 2: act, then tell |
| Climate | thermostat, fans, AC | 2 |
| Media | speakers, TV, music (Spotify/Snapcast) | 2 |
| Appliances / plugs | desk lamp, coffee maker, fans, printers | 2 |
| Blinds | open/close | 2 |
| Security | locks, garage, alarm, cameras on/off | 3: ask first |
| Computers | wake/sleep/lock PC (via the desktop bridge or Wake-on-LAN) | 3 |

How devices are known: `environment.devices` rows map to Home Assistant
entity ids (`home_assistant/entities.py`). Rooms are `environment.rooms`.
Natural-language targets ("the lamp by the couch") resolve against these
tables, so she never needs command syntax.

Scenes ("movie mode", "goodnight", "leaving") are defined in HA and called by
name. Scripts and automations aren't offered: a name doesn't say what one does. Adding one in HA makes it
voice-controllable with no code change.

Two integration paths exist, and the plan starts with the simpler one:
1. **Direct tool** (recommended first): the agent calls Home Assistant via its
   MCP server / REST API as a tool.
2. **`services/home` mediator:** for retries, local-network-only calls, and
   non-HA devices (MQTT, Kasa). Introduced when path 1 isn't enough.

## Hardware shopping list (starter)

What to buy for a studio, with prices, and the setup steps: [hardware.md](hardware.md). This is the whole-house list.

| Item | Why |
|---|---|
| Home server (Beelink SER7 / NUC 13 Pro, 32 GB) | Runs the whole stack |
| Home Assistant (Green/Yellow, or container) + Zigbee dongle | Device hub |
| ReSpeaker-class USB mic array × rooms | Far-field voice input |
| Raspberry Pi + speaker × rooms (Snapcast clients) | Synchronized speech/music output |
| 1–2 RTSP IP cameras | Presence and events |
| Smart bulbs/plugs (Zigbee, Matter) | Things to control |
| Optional GPU | Faster local STT / vision |
