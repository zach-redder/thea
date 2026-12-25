# Changelog

What changed in THEA, newest first. Every part of her (agent, voice, web, desktop) carries the
same version. How a release is made: [docs/development.md](docs/development.md#releases).

While she's 0.x, the middle number goes up when she can do something new and the last one when
something is only fixed. 1.0.0 is the day she runs the apartment.

## 0.2.1 (2026-12-25)

### Fixed

- A helper working in the background can no longer change how she should be. One started in private mode could have
  kept something after private mode ended.

## 0.2.0 (2026-12-25)

### New

- **She reports in when you sign in to the PC.** Out loud: how the start went, how the computer is
  doing, anything that needs attention, and what's next today. Once per sign-in. If she slept through the night,
  signing in wakes her.
- **She speaks up when it matters.** When to leave for something on the calendar, with live traffic; a
  heads-up ten minutes before anything starts; a nudge when you usually run and haven't in days. On the
  phone, and out loud at the PC. "Speaks up by herself" in Settings switches it off.
- **What you ask for once, sticks.** "Shorter answers", "stop doing that": she keeps it for good. Settings
  lists what she's following, and you can add or drop one.
- One version number for everything, this changelog, and the version at the bottom of Settings.

### Changed

- She runs on Claude Sonnet 5.6 and Haiku 5.5: cheaper, better at following instructions, and she thinks
  harder while working on the PC than while chatting ([ADR 0023](docs/decisions/0023-models-that-think.md)).
- Plain questions go to the better model too. Only greetings and thanks still take the fast one.
- With guests she's better company, and firmer about what's yours.

## 0.1.0 (2026-12-25)

The first THEA that works from end to end.

- **Talking:** chat in the web app and on the phone, streamed, in one conversation across devices. Her own
  voice, "Hey THEA" from a room microphone, interrupting her, and the iPhone's Action button.
- **Memory:** she remembers across conversations, sums up at night, and forgets when asked. Pages for what
  she remembers and what she knows about you.
- **Tools:** calendar, mail, files, contacts, music, GitHub, web search, weather, directions, Garmin and
  more, with approvals for what goes out into the world.
- **Your day:** Today, Habits, Stats and Life log pages, reminders, notifications and a morning brief.
- **The PC:** a desktop app that lets her use it freely, asking only about what counts. Transcripts of
  calls. She knows your voice, and talks with others without giving anything of yours away.
- **Home:** rooms, scenes and devices through Home Assistant, ready for the hardware.
- **Running:** in the background on Windows, reachable from the phone over Tailscale, with modes for
  private, asleep and off.
