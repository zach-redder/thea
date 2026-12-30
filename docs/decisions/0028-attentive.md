# 0028: Knowing who's meant, following up, getting things ready, protocols, and when to be quiet

**Status:** accepted (0.6.0). When only her name counts was narrowed by [ADR 0032](0032-when-her-name-is-needed.md)

## Context

Zach asked for five things that make her feel like someone in the room: talking without "Hey THEA", asking the day
after how something went, getting things ready unasked, "movie night" as one word for many changes, and learning
which of her remarks are welcome.

## Decisions

### 1. Who's meant

A cascade, cheapest first. The voice service decides the clear cases from the words, the voice and the moment. New:

- **Another program is using the microphone** (Windows keeps track of this): Zach is on a call or recording, so out
  of the blue only her name counts.
- **Unclear sentences in Zach's own voice** ("what time does the game start") used to be dropped. They now go to the
  agent with `addressed` below 0.85, and the fast model reads the sentence with the last few turns and says how
  likely it is that she's meant. Below the bar it's dropped, and nothing is saved or logged.
- **She learns.** "I wasn't talking to you" takes back the last thing she answered by herself and raises the bar;
  repeating with her name what she had let pass lowers it. Only counts are kept, never the words.

The cost is privacy: sentences that may not be for her now reach the model provider. So: only Zach's voice, never on
a call or in company, not muttering, at most 150 a day, and a switch ("Only when I say her name") that turns all of
it off, the clear cases too.

### 2. Following up

When a conversation is filed, the memory of something still to come can be marked worth asking about. The day after
(up to three days), once Zach is at the PC in the daytime, she asks, once. One question a day. Yesterday's calendar
memory can serve too. It's an occasion in `moments.py`, so the same quiet applies.

### 3. Getting things ready

- **Before something on the calendar** (15 minutes, only events Zach made himself, only at the PC): she looks for
  files and folders with those words and opens the ones that fit. The model picks from a list by number, so it can't
  open anything that wasn't found, and only documents and folders are on the list.
- **Mail:** unread mail from a person that wants an answer gets a draft in its thread. The model has no tools and
  sees nothing about Zach but a first name, so a mail can't make it give anything away. The draft goes only to
  whoever wrote. Nothing is sent; sending still asks.

### 4. Protocols

A name, steps to start with, steps to end with, a mood, and whether she keeps quiet meanwhile. Steps are calls of
her own tools, limited to what's easily undone: lights, music, windows, opening things. Different kinds run at the
same time. No model is needed to start one. "Movie night" and "focus" are there from the start and can be changed or removed.

Commands, mouse, files and mail can't be steps: a protocol runs later without a look at what it says. One made after
reading outside text stays marked, so opening things from it asks like it would have then.

### 5. When to be quiet

Every remark is counted as answered (Zach says something within two minutes) or ignored, by kind and part of the
day. A kind or time of day that's mostly ignored comes up less, down to about one time in seven, so it can recover.
"Not now" counts triple and buys an hour of silence. Reminders, time to leave and approvals aren't remarks.

### Where it's kept

No new tables: protocols and the switch are `thea.prompts` rows with a context of their own (as wishes already are),
counts are daily rows in `stats.metrics` (area `learned`), and the mark on a memory is in its `notes`. Settings shows
what she has learned, and can clear it.

## Consequences

- Unclear sentences take about half a second longer, for the extra look.
- The names of protocols count without her name only if they're more than one word: "focus" alone turns up in videos.
