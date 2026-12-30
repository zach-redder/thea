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
| [Cameras](#5-cameras) | Who's home, visitors, packages | The webcam works; more cameras are code |

Suggested order: hub, then a microphone for the main room, then the server. Buy
one of each before buying for every room.

## What to buy for a studio

One room, so one of everything. Prices are US, before tax, looked up on 2026-12-25; they move a lot.

**First, about $300 to $400:**

| Buy | About | Why this one |
|---|---|---|
| USB speakerphone: EMEET M0 Plus | $55-80 | Microphone and speaker in one, and it cancels its own echo, so talking over her works better. Rated to about 10 ft: put it between the desk and the bed |
| Used business mini PC: ThinkCentre M720q/M920q Tiny or OptiPlex Micro, i5-8500T, 16 GB | $90-180 | Runs Home Assistant now, and has room for THEA herself later |
| Home Assistant Connect ZBT-2 | $49 | The radio that talks to the devices. Use its cable to keep it away from the PC |
| ThirdReality ZL1 color bulbs, 4-pack | $30 | Lights are what you'll use daily. Check the sockets are E26 |
| ThirdReality Smart Plug Gen3, 4-pack | $45 | Lamps, fan, coffee maker; they also extend the Zigbee network |
| ThirdReality motion sensor | $12-20 | Lights that follow you |

**Later, if you miss it:** a contact sensor for the door (about $20), more bulbs.

**The easy way out:** a Home Assistant Green ($199) instead of the mini PC. Less to set up, but it will only
ever run Home Assistant.

**Skip for now:** a Raspberry Pi per room and Snapcast (there is one room), network cameras (nothing reads them yet), a
GPU, a smart lock or thermostat (ask the landlord first), and Wi-Fi bulbs that need their maker's cloud. An
infrared blaster for a TV or window AC (about $25) works with Home Assistant, but THEA can't use its remotes yet.
Never put a space heater on a smart plug, and an AC only if the plug's rating covers it.

She controls lights, switches and plugs, fans, media players, thermostats and scenes.

### Before there's a hub

- **Speakerphone:** works with THEA the day it arrives.
- **Shelly Plug US Gen4** ([about $20](https://9to5mac.com/2025/12/10/shellys-new-plug-gen4-is-a-powerful-matter-smart-plug-for-less-than-20/)):
  Wi-Fi, with control inside your own network, and Zigbee and Matter for later. THEA has no connector for it yet; a small one would do
  without a hub, and Home Assistant takes the same plugs over afterwards.
- **Wait with** the ThirdReality bulbs, plugs and sensors above: they speak only Zigbee and do nothing without a hub.

## 1. Smart home hub

A small computer running Home Assistant (the mini PC above, or a Home Assistant
Green) with a Zigbee USB stick, plus bulbs or plugs that work with it.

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

A USB speakerphone with echo cancellation, or a far-field microphone array and a
speaker, on a computer that stays on.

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

A spoken yes approves what she asks about, so without a learned voice anyone could give it. Locks always need a voice
she knows, or a tap.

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

She sees through the webcam on the PC (`just setup`, `just eyes-model`, then "open your eyes"). `CAMERA_INDEX` in `.env` picks one if
there are several.

- [ ] It sees the desk best. A second USB webcam on a shelf that looks at the door and the room would show her what he carries in and
  out, and leave the first one to hand control. Reading two at once isn't built yet.
- [ ] Network cameras (RTSP) aren't read yet.

## Hands

The webcam is enough for all gestures. Better light is the cheapest improvement: a lamp towards you, not behind you.

A tracker with infrared cameras (Ultraleap Leap Motion Controller 2) follows fast hands better and in the dark. Checked in December 2026:
[Ultraleap](https://www.ultraleap.com/product/leap-2/) lists it from $219, but
[RobotShop](https://www.robotshop.com/products/ultraleap-leap-motion-controller-2) marks it as discontinued and other shops as sold out. THEA doesn't
read it yet, so don't buy one for her before that's built.

## A hologram in the room

Checked in December 2026: nobody sells a hologram that floats free in the air and can be touched.
[FlexiVol](https://www.eurekalert.org/news-releases/1079350) (Public University of Navarra) can be grabbed by hand, but it's a
lab prototype. What can be bought is a screen with depth, without glasses: Looking Glass'
[Hololuminescent Display](https://lookingglassfactory.com/hld-overview),
[about $2,000 for 16 inches](https://checkout.lookingglassfactory.com/products/hld-displays-pre-order).

### The orb as a hologram

What you can build now is a reflection that seems to float (Pepper's ghost). THEA has a page for it: open **More → Orb display** (`/orb`)
on a spare tablet or screen that's paired with her. It shows only the orb on real black, live, with three layouts:

| Layout | Setup |
|---|---|
| Just the screen | A tablet or monitor standing up |
| One sheet of glass | The tablet lies flat, one clear sheet leans over it at 45° with its lower edge at the back |
| Pyramid | The tablet lies flat, a four-sided pyramid stands on it, point down |

- Plain acrylic or glass reflects [only about 4%](https://wp.optics.arizona.edu/oscoutreach/peppers-ghost), so it needs a dim room and full
  brightness. Beamsplitter glass, [sold at 30 to 40%](https://www.instructables.com/DIY-Hologram-Pyramid-and-Peppers-Ghost), is much brighter.
- **LED fans** that spin a picture in the air run from [about $77](https://www.newegg.com/p/0FC-065A-003D4) up. They play uploaded clips, so the
  orb would loop instead of reacting to her. They make noise, and need a cover.

Not tried with real glass yet.

## Glasses

Looked into in December 2026, from articles about Meta's developer tools, not tried and not checked with Meta itself.

- **Meta Ray-Ban Display** (about $799, with a wristband that reads finger movements) comes closest to the films: a small screen in
  one lens. In developer mode it can show a web page of your own, controlled with the wristband. Such a page gets no camera or
  microphone. A phone app can get further.
- **Ordinary Ray-Ban Meta** glasses give a phone app the camera, microphone and speakers, but show nothing.
- Neither lets another assistant have its own wake word: it starts with "Hey Meta" or a tap.

So it takes two pieces: a small page of the web app made for that screen, and an iPhone app for talking and seeing. Both would use
the API she already has over Tailscale. Worth starting once her phone side is an app anyway. Sources:
[vr.org](https://vr.org/articles/meta-ray-ban-display-developer-sdk-2026),
[rbkavin.studio](https://rbkavin.studio/insights/meta-wearables-device-access-toolkit.html).

## Not hardware, still waiting

- [ ] Plaid approval: put the Production secret in `.env`, restart the agent.
- [ ] The first spoken word within 1.5 s: not measured on a full turn since the
  latest speed work.
