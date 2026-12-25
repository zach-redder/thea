# Once the hardware arrives

Everything through Phase 7 that can be built without hardware is built. This is
what's left, per thing you buy: what to plug in, what to set, and what still
needs code. Tick it here and in the [implementation plan](implementation-plan.md).

| Hardware | Unlocks | Left to do |
|---|---|---|
| [Smart home hub and devices](#1-smart-home-hub) | Lights, music, heating, locks, scenes | Setup only |
| [Room microphone and speaker](#2-first-room) | "Hey THEA" in a room | Setup only for one room |
| [More rooms](#3-more-rooms) | Talking to her anywhere | Setup and code |
| [Home server](#4-home-server) | She's on when the PC is off | Setup; the first real deploy |
| [Cameras](#5-cameras) | Who's home, visitors, packages | Mostly code (Phase 8) |

Suggested order: hub, then a microphone for the main room, then the server. Buy
one of each before buying for every room.

## 1. Smart home hub

A Home Assistant Green, or Home Assistant in a container on the server with a
Zigbee USB stick, plus bulbs or plugs that work with it (Zigbee or Matter).

- [ ] Set up Home Assistant and add the devices.
- [ ] Give each device a clear name and put it in an **area**. She takes names and
  rooms from there. A bulb without an area can't answer to "the office lights".
- [ ] In your Home Assistant profile, create a long-lived access token. In `.env`,
  set `HOME_ASSISTANT_URL` and `HOME_ASSISTANT_TOKEN`, then restart the agent.
- [ ] Open **Home** in the app: every room and device should be there.
- [ ] Try "turn off the office lights", "dim the bedroom to 30", a scene by name.
- [ ] Lock test: it has to ask, every time.
- Everyday things (`home_control`) happen without a question. Locks, garage doors
  and anything that opens the house (`home_secure`) always ask.
- [ ] Create the scenes you want ("movie mode", "goodnight") in Home Assistant.
  Scenes work by name; scripts and automations are deliberately not offered.
- [ ] Motion sensors: with one per room she can tell which room you're in when you
  haven't spoken.

Tested so far only against a pretend house (`just fake-home`).

## 2. First room

A far-field USB microphone array (ReSpeaker class) and a speaker, on a computer
that stays on.

- [ ] Plug both in. In `.env` on that computer set `VOICE_ROOM` to the **same name
  as the Home Assistant area**, and `VOICE_MICROPHONE` / `VOICE_SPEAKER` to part
  of the device names if they aren't the system defaults.
- [ ] `just voice`, then switch listening on under Settings.
- [ ] From across the room: "Hey THEA", a follow-up without her name, "stop", and
  "stop listening".
- [ ] With the TV on for an evening: count how often she answers something that
  wasn't for her.
- [ ] Check she doesn't hear herself through the speaker. Headphones hid this in
  testing so far.

- [ ] `just voice-model`, then Settings → **Knows your voice** and read the text aloud from where
  you normally talk. Until then **anyone in the room can talk to her**.

Approvals are never by voice, so nothing that asks first can be approved that way.

## 3. More rooms

A Raspberry Pi with a speaker and a microphone per room.

- [ ] *Code:* the agent speaks through one voice service today
  (`voice_service_url`). It needs one address per room.
- [ ] *Code:* `output/snapcast.py`, for the same music or speech in several rooms
  at once. Set `SNAPCAST_HOST` when it exists.
- [ ] *Code:* when two rooms hear the same sentence, only one should answer.
- [ ] Decide where speech becomes text: a Pi is too slow for the current model, so
  it would run on the server. That changes a privacy rule (sound would leave the
  room's device, though not the house), so it needs a decision record first.

## 4. Home server

A small always-on computer (for example a Beelink SER7 or NUC 13 Pro, 32 GB).
Until then she runs on the PC and is off when it is.

- [ ] Follow [`infra/deploy/README.md`](../infra/deploy/README.md). The Docker setup
  is checked in CI but hasn't run on a real server yet.
- [ ] Move the database with `pg_dump`, and copy `.env`. Without the same
  `CREDENTIAL_ENCRYPTION_KEY`, every account has to be connected again.
- [ ] Tailscale: `tailscale serve` on the server, never Funnel. Update
  `WEB_BASE_URL`, `CORS_ORIGINS` and the web build's API address, then the
  redirect addresses at Google, Spotify and Twitch.
- [ ] Pair the phone again, and change the addresses in the desktop app
  (tray, Connection).
- [ ] Nightly backups and one practice restore (Phase 9).
- [ ] A GPU is optional; it speeds up speech-to-text.

## 5. Cameras

One or two cameras with RTSP on the home network. None in bedrooms or bathrooms.

- [ ] Give each a fixed address and its own password. Put the streams in
  `CAMERA_URLS`.
- [ ] *Code (Phase 8):* `services/vision` is a skeleton: person detection, scene
  description, a privacy switch per camera. Nothing reads a camera yet.

## Not hardware, still waiting

- [ ] Plaid approval: put the Production secret in `.env`, restart the agent.
- [ ] An iPhone or Android phone test of push notifications.
- [ ] The first spoken word within 1.5 s: not measured on a full turn since the
  latest speed work.
- [ ] Which smart-home brands you own or want. The hub choice depends on it.
- [ ] Phase 8 without cameras: whose voice it is, speech meant for her without her
  name, preferences. This can start before any of the hardware above.
