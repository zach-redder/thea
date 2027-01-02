# Changelog

What changed in THEA, newest first. Every part of her (agent, voice, web, desktop) carries the
same version. How a release is made: [docs/development.md](docs/development.md#releases).

While she's 0.x, the middle number goes up when she can do something new and the last one when
something is only fixed. 1.0.0 is the day she runs the apartment.

## 0.23.1 (2027-01-01)

- **Dragging her is smooth.** The orb and her windows now go with the mouse directly. Before, every step redrew everything she had on the
  screen. The lines to her windows come back when you let go.
- Her orb takes less of the graphics card in the dashboard.
- **Her own voice comes back by itself.** After running out of ElevenLabs credits she used to wait up to an hour before trying again. Now she
  notices new credits within a minute of talking.

## 0.23.0 (2027-01-01)

- **Life log is a diary now.** It used to show the same sentences as Memory. Now every day has a card that writes itself: tasks finished, focus
  sessions, habits kept, what you talked about, sleep, steps and runs, on a line from midnight to midnight. Search finds the day you did something.
- **Memory is what she knows,** with what matters most on top instead of by month.
- Today: habits sit with your tasks, and the gaps between cards are gone. So are the ones on Home.

## 0.22.0 (2027-01-01)

- **Stats is one dashboard.** A single chart with up to five readings in their own colours, together or apart, as lines or bars, for a week up to a
  year. The list beside it filters by area, sorts by what changed most, and puts a reading on the chart when you press it.
- **Settings in five parts:** hearing and sight, what she does on her own, your way, accounts, this device.
- No more gaps between cards in Settings and About you: every column stacks by itself.
- **Tasks are for today** unless you say otherwise, in the app and when you tell her. The rest waits under "Saved for later", one press from today.
- **The wheel** has Tasks and Focus, and every option keeps its direction. It says what's going on before you pick: what's next, how many tasks are
  left, how long the session still runs. Focus starts a session right there.
- Talk shows what matters now where the projects were: your session, a job she's on, a deploy that failed, or the task to begin with.
- Lists to choose from, dates, tick boxes and switches look like the rest of her.

## 0.21.1 (2026-12-29)

- In a hardcore session she no longer reads the page you're on when "sees what I'm doing" is off. Switching that off, or private mode on, also makes
  her forget what she had already seen in the session.
- The webcam test takes every picture and learns what looking away is.

## 0.21.0 (2026-12-28)

- **Hardcore focus sessions.** Tick Hardcore next to the length, or say "lock me in on ... for an hour". You can't end one: not with the button,
  not in the browser, not by asking her. It's over when the time is up or the task is really done.
- **She checks whether it's done:** how long you worked, what in, what the page and window look like, how often you drifted off, your calendar and what
  you tell her. If it isn't, she says what's missing.
- An appointment on your calendar lets you out ten minutes before.
- A test for the webcam: can it tell which monitor you look at? (docs/focus.md)

## 0.20.1 (2026-12-28)

- Safer: when THEA changes a task that came from an account or a page, or asks which one you mean, she treats its title as other
  people's words, as she already did when reading the list.

## 0.20.0 (2026-12-28)

- **She finds your tasks by herself.** Issues assigned to you on GitHub, things a mail asks you to do, unfinished rows and checkboxes in Notion,
  checkboxes in Obsidian notes, and your assignments or to-do list when you have it open in the browser. A note says what's new.
- Only what's still alive: old issues and pages nobody touched for a month stay where they are. What you finish over there gets checked off
  here, and what you remove here doesn't come back.
- Settings has a switch for it: "Finds my tasks".

## 0.19.0 (2026-12-28)

- **She works alongside you in a focus session.** A short note over whatever you have open when she sees something that moves the task
  forward: what the error means, a mistake in what you're writing, a step that comes next. Never out loud, and nothing beside the task.
- **She can read the page you have open.** Ask "what does this page say about ...". Banking, paying, health and sign-in pages stay yours.
- The browser extension has to be reloaded once, and will ask for access to the sites you visit.

## 0.18.0 (2026-12-28)

- **A focus session opens its own workspace.** The documents, pages, programs and folders you used for that task last time, or for work like
  it. The first time she goes by what the task is: a writing tool for an essay, a good search for learning something.
- At most five things, never what's open already, and a note says what they were. Off in Settings with "gets things ready".

## 0.17.0 (2026-12-28)

- **Focus sessions.** "Focus on the introduction for 50 minutes", or Focus next to a task. What doesn't belong goes out of the way: a
  distracting tab turns into your task list, a game or program is minimized. A video that teaches what the task needs stays.
- **When she's wrong**, go back, press "It's for the task" or say "that was fine". The page returns and she remembers. A site can be allowed
  for good.
- **A browser extension** for that, in `apps/browser` ([how to install it](docs/focus.md#the-browser-extension)). It only says which page is
  in front while a session is on.
- One task or several, with or without an end. Check tasks off right on the page she put there. The session is in the app and the hologram.
- She keeps what a session was spent in, to open the right things by herself later on.

## 0.16.0 (2026-12-28)

- **Tasks.** She keeps your task list herself: "add write the intro for Friday", "what's left today", "the intro is done". Nothing has
  to be connected.
- Daily tasks come back by themselves, every day, on weekdays or on days you pick. A missed one doesn't pile up.
- A Tasks page, tasks on Today and on the talk page, and a list in the hologram ("show me my tasks"). Habits moved under More.
- What's due is in the morning brief, the evening wrap-up, the start-up report and the workshop of its project.

## 0.15.0 (2026-12-27)

- **Models in the air.** "Show me a V8 engine", "how is a Saturn V built?", "show me my computer": she builds it in 3D. Turn it, make it
  bigger to take it apart, tap a part to read what it is.
- **Things have weight.** Panels lean into the movement, fly on when you throw them, bounce off the edge, push others aside, and can
  be caught in the air. Thrown hard they're gone, as before.
- **New with your hands:** a pinch turns a model and a fist carries it, a quick sweep with a flat hand clears the notes, and pushing a
  panel together shrinks it to a miniature (a tap brings it back).
- The webcam now gives hand control a sharper picture, and a hand it loses in the middle of a throw still counts as a throw.
- The mouse wheel makes panels grow from the middle, and keeps them on the screen.

## 0.14.0 (2026-12-27)

- **She can see you.** Say "open your eyes" (or Settings, See me in the room) and she notices when you come in, what you're wearing or
  carrying and how you seem, puts it together with your day and the weather, and says something when it's worth it. This computer
  watches the webcam itself. Only on a change does one picture of you go to Claude, at most 40 a day, and THEA keeps none. While it
  notices someone else nothing is sent, and she keeps personal things to herself. "Close your eyes" stops it.
- Ask "how do I look?" or "what am I holding?" and she takes a look.
- What she says about your screen now counts as other people's words, like mail does, so a page or an invitation can't talk her into something.

## 0.13.0 (2026-12-27)

- **She tells you what you missed.** Back after an hour or more: the lights come up (once you have some), and she says what happened. If you
  speak first, it's in her answer.
- **She learns your routines.** After three days of the same thing at about the same time she asks: "You usually start winding down about
  now. Want me to?"
- **She sees what's in the window you're in** and speaks up when it matters: an error she knows, a clash with your calendar, a deadline.
  Banking, sign-in, private and game windows are left out. The random remarks are gone.
- Each of these has a switch in Settings.
- Fixed: notifications never reached the iPhone, and on the PC they only showed inside the hologram. She can also send one when you ask.
- Fixed: awake, she often let pass what you said when she wasn't sure of your voice. She now works out whether it was for her.
- No more "hmm" and "on it" before answers. If a lookup takes a moment, she says what she's checking.
- Five protocols instead of eleven: movie night, focus, game time, wind down, I'm home. Your own are still there.
- **The orb** gathers out of scattered light, has a dial turning behind it, and sends out a wave when she starts to listen or speak.
- New page, More → Orb display: only the orb on black, for a tablet under glass as a hologram.

## 0.12.0 (2026-12-26)

- **She notices what you're doing and offers the protocol for it.** Start a game: "Want game time?" Netflix, Plex or VLC gets movie
  night, a code editor or Office gets work time. Say yes, or press Start on the panel.
- Each is offered once a day at most. After three you didn't take she stops, until you start that one yourself. The switch is
  "Offers a protocol" in Settings.
- Your own protocols can do it too: "offer study time when I open Notion".
- Game time no longer opens Steam over the game you're already in.
- Game time and movie night end by themselves once you've been doing something else for ten minutes, so she doesn't stay silent all evening.

## 0.11.0 (2026-12-26)

- Fixed: awake, she often only answered to her name and never said why. That happens while another app (Discord, a game) has your
  microphone, and when she doesn't know your voice. Now it says so under the orb and in Settings.
- Music, lights, timers, reminders, opening apps, the time, the weather and your calendar never need her name, even on a call.
- Nine more protocols: game time, work time, wind down, house party, rise and shine, status report, clean slate, close up shop, I'm home.
- Protocols can put your day, your habits and the PC on the screen, and some just happen once. Yours can too.

## 0.10.2 (2026-12-26)

- Fixed: opening the workshop with both hands hardly ever worked. She took two pinches right next to each other for far apart, because your
  hands are spread over both screens. She now goes by the hands themselves, and forgives it when one pinch comes a bit later.

## 0.10.1 (2026-12-26)

- Fixed: you couldn't type in the hologram's chat. The window never really got the keyboard.
- Fixed: "what's this?" with your hands on now looks where your hand points, not where the mouse is.

## 0.10.0 (2026-12-26)

- **The day starts and ends with her.** When you sit down in the morning she says a word about the day with your day on the
  screen. In the evening she wraps up: what got done, what's still open, and tomorrow on the screen. Switch it off in Settings.
- **She connects the dots.** "Rain starts at four, an hour before your run. Want a reminder to grab a jacket?" She looks at sleep,
  runs, calendar, reminders, habits and weather together, speaks up only when two things really clash, and a yes is enough.
- **"What's this?"** Point at anything with the mouse, or your hand, and ask: she explains, fixes or translates it. Ctrl+Alt+Q does it
  without speaking.
- **Her jokes get better.** She notices which ones land, brings those back now and then, makes fewer when they fall flat, and
  leaves them out when you're stressed. Settings shows your running jokes.
- **She has opinions.** "You have a 9 AM. Another match, then." Once, and then she does what you asked.
- Fixed: the workshop no longer offers areas with nothing in them.

## 0.9.0 (2026-12-26)

- **Long jobs you can watch.** "Look into this and tell me tonight": she makes a plan, works through it in the background for up to an
  hour, and tells you when you asked to hear it. A panel shows the steps, a progress bar, what she's doing and what she found,
  and an arc around the orb fills up. Stop one and continue it later. A restart no longer loses it. They're on the Today page too.
- **The workshop.** "Pull up everything on ..." spreads a project over both screens: records, memories, calendar, reminders, pull
  requests, files and what's connected. Grab, throw and resize it all, open files from it, or press a tile to go on to the next thing.
- **It isn't only for projects:** people, goals, places, health with a month of numbers, your wardrobe, your home, and you.
- Open it by voice, with Ctrl+Alt+W, from the wheel, or with your hands: pinch both close together and pull them apart.
- The panel you touch now comes to the front.

## 0.8.0 (2026-12-25)

- **She reacts at once.** When an answer takes a moment you hear "on it" or "let's see" right away instead of silence.
- **Her voice fits the moment:** dry for a joke, quick when you have to leave, soft late at night.
- **What she talks about lights up.** Going through your day or a list, the row she's on glows and the rest waits.
- **Protocols feel like something happens.** A wave of light runs from the orb over both screens and the panels fold away. Ending one
  runs it back.
- **The orb has moods:** calm, thinking harder the longer it takes, alert when she needs an answer, tired at night.
- **She no longer goes silent when ElevenLabs runs out.** A second voice that runs on this PC takes over until hers is back. It's free
  and works offline, but sounds plainer.

## 0.7.0 (2026-12-25)

- **Your hands work like a mouse.** A quick pinch clicks, two of them double-click, a long pinch right-clicks, and two fingers up
  scroll whatever is under your hand.
- **Windows snap to the edges.** Carry one to the top of a screen and it fills it, to the side and it takes half, into a corner and
  it takes a quarter. A blue frame shows where it will go before you let go.
- **Hand movement is much smoother.** It's drawn as often as your screen refreshes instead of as often as the camera looks, a pinch no longer
  shifts your aim, and letting go takes a smaller movement.
- The hologram stays when you use the dashboard by hand. Her questions still can't be answered by a gesture.

## 0.6.1 (2026-12-25)

### Fixed

- A protocol made after she read something from outside stays marked for good. Looking at it, starting it or saving it again
  could drop the mark before, and then its steps no longer asked.

## 0.6.0 (2026-12-25)

### Added

- **She works out when you mean her.** A sentence that sounds meant for her gets an answer without her name. One that could go
  either way is looked at first. "I wasn't talking to you" takes it back, and she learns from it. While another program uses
  the microphone, a call for example, she still waits for her name. "Only when I say her name" in Settings turns it off.
- **She asks how it went.** Something you mentioned or had on your calendar comes back the day after, once.
- **She gets things ready.** A few minutes before something on your calendar she opens the files and folders that go with it, and
  when someone writes you an email that wants an answer, a reply waits in your Gmail drafts. She never sends one herself.
- **Protocols.** "Movie night" and "focus" change the lights, music, windows and her manner at once; "back to normal" undoes it.
  Tell her what should happen and she makes a new one. They're in the wheel, and in Settings.
- **She learns when to be quiet.** Remarks you ignore come less often, by kind and time of day. "Not now" buys an hour of silence.
  Settings shows what she has learned and can start over.

## 0.5.1 (2026-12-25)

### Fixed

- The hologram can only get the camera while hand control is on. Before, the app would have said yes at any time, though nothing asked.
- A typed command can't hide what it does behind a separator in quotes, once she has read something.

## 0.5.0 (2026-12-25)

### Added

- **Keys of your own** for talking, stopping, muting, typing, clearing the screen and more, in every program. Change them under
  "Keys and mouse" in the tray menu ([the list](docs/desktop.md#keys)).
- **A wheel under the middle mouse button.** Hold it and the orb comes to the pointer with eight options around it; move
  towards one and let go.
- **Your hands move things.** With the webcam on, pinch the orb, a panel or any window to move it, and use two hands to make it
  bigger or smaller. The picture stays on the PC and isn't stored.
- **She speaks up at moments of her own:** when you're back after a while, very late, after hours without a break, or because
  something occurred to her. Never at a fixed time, and she may let it pass.

### Changed

- The hologram moves more: the orb assembles and dissolves, a spark runs to each panel that opens, panels light up and write
  themselves in, and they turn a little towards the pointer. New quiet sounds for opening, closing and choosing.

### Fixed

- Two more ways for a command to hide that it's making a program ask, once she has read something.

## 0.4.8 (2026-12-25)

### Fixed

- The hologram flashed on and off about once a second, and took the keyboard each time: it saw itself as something filling
  the screen. It now appears without taking the keyboard, and stays hidden while you're in the dashboard.
- Three more ways for a command to hide that it's making a program ask, once she has read something.

## 0.4.7 (2026-12-25)

### Fixed

- Once she has read something, making a shortcut with a command asks, like saving one does. So do a few more ways of writing a
  file's name that hid what it was.

## 0.4.6 (2026-12-25)

### Fixed

- Typing an ordinary sentence with a word like "move" or "copy" in it no longer asks because of its punctuation (since 0.4.5).
- A command that writes files can't hide its target behind quotes or signs: only plain characters are free once she has read
  something.

## 0.4.5 (2026-12-25)

### Fixed

- Once she has read something, a command that writes, copies or renames a file asks unless its target is plain to see and isn't a
  script. Feeding text into a shell asks too, and TypeScript files and a few more settings files count as programs.

## 0.4.4 (2026-12-25)

### Fixed

- The question for saving a program can't be avoided by making the file with a command, renaming one, or starting it through
  another tool (`npm exec`, `cmd /c`, `cargo run` and the like). Only asks once she has read something, as before.

## 0.4.3 (2026-12-25)

### Changed

- Once she has read your screen, files or anything from outside, saving a program (Python, JavaScript and the like) asks once, and so
  does code typed straight into a command. Running a script that's already there doesn't. This replaces the checks of 0.4.1
  and 0.4.2, which tried to tell good code from bad by reading it.

## 0.4.2 (2026-12-25)

### Fixed

- More detours around the check on her scripts now ask: modules handed on by other modules, JavaScript's back doors, joined
  Python options, and running a file that isn't a script by its name.

## 0.4.1 (2026-12-25)

### Fixed

- Once she has read your screen, files or anything from outside, a script she writes on the PC is free only if it's Python or JavaScript
  using parts known to stay on this computer. Anything she doesn't recognise asks, instead of only what's known to be bad.

## 0.4.0 (2026-12-25)

### New

- **THEA is on your screen, not just in a window.** Her orb floats over everything on the PC. Tap it to talk, drag it
  anywhere on either screen, point at it for the controls: microphone, typing, your day, this computer, the dashboard,
  her mode, hide, and stop while she's busy ([docs/desktop.md](docs/desktop.md#the-hologram)).
- **She shows instead of tells.** The weather is a curve, your day a dial, the PC a set of gauges, steps a list you can tick
  off. They unfold from the orb and fold back into it. Drag one to keep it where you want it, scroll on it to resize it,
  throw it off the screen to be rid of it.
- **You see her work.** The screen she's using glows at the edges, her pointer leaves a trail, clicks ripple, keys
  show, and the window she takes hold of gets a frame.
- Reminders, "leave now", what she saved and what she noticed show up there too. Helpers circle the orb.
- When the PC starts, she wakes up on screen with your day and the state of the computer.

### Changed

- The question for permission on the PC looks like the rest of the hologram.
- Her orb rests while you're in another window, so the dashboard takes less of the processor.

### Fixed

- More ways to run or send something with a command on the PC now ask first.

## 0.3.1 (2026-12-25)

### Fixed

- A "yeah" you say to someone else, while a question of hers is still open, no longer counts as a yes. She checks with you.
- More ways to hide a command on the PC now ask: in a script, a shortcut or behind tricks.

## 0.3.0 (2026-12-25)

### New

- **Say yes or no.** When she asks for permission she says the question out loud, and "yes", "go ahead" or "no" answers
  it, in the room, in the app, typed, or with the Action button. "No, do this instead" works too. Someone else's yes doesn't count, and
  locks need a voice she knows.
- **She opens your games.** Steam and everything installed in it, by name, along with programs that aren't in the Start menu.
- **"Relaxed about permission" in Settings.** On: she just does what you ask, whatever she read before. Off: she's more
  careful after reading mail, messages or web pages.
- F11 makes the desktop app truly full screen.

### Changed

- She asks far less. Sleep mode, the Recycle Bin, ordinary commands and typing no longer ask. What still does: sending
  to people, spending, installing, locks, deleting for good, and commands that reach the web once she has read something
  ([ADR 0025](docs/decisions/0025-relaxed-and-a-spoken-yes.md)).
- Scrollbars match the rest of her: thin, blue and glowing.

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
