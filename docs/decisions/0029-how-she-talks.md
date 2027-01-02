# 0029: Reacting at once, a tone that fits, showing what she says, and a voice for when ElevenLabs is out

**Status:** accepted; the short sounds before an answer were dropped in [0034](0034-when-it-matters.md) (0.8.0)

## Context

After Zach stops talking, the first sound takes about 2.7 s when she has to think. Silence that long feels like a
machine. She also said everything in one tone, and the panels just stood there while she talked about them. And the
free ElevenLabs plan has 10,000 characters a month: once they're gone she was mute until the next month.

## Decisions

### 1. A reaction, only when the answer isn't there yet

If there's nothing to say after 0.3 s she makes a short sound that fits: "On it" for a request, "Let's see" for a
question, nothing for small talk, never the same one twice in a row. Code picks it, not a model: a model would be
the very wait it's meant to cover. Each is made once per voice and kept as a file, so it plays at once and costs nothing.
She doesn't react when she only guessed that she was meant. The reaction isn't part of the reply, isn't saved, and
hearing her own "mm-hm" come back doesn't count as someone talking.

### 2. The model says how, code turns it into a voice

In a spoken conversation she may start a sentence with `[dry]`, `[warm]`, `[soft]` or `[quick]`. `runtime/delivery.py`
takes these out of the stream, so they're never shown or saved. The voice service turns the four names into whatever the
voice understands (a direction and a pace for ElevenLabs, pace and loudness for the local one). Only these four: other
brackets are still removed, because outside text could contain them. In quiet hours she's soft by default, and "time to
leave" is quick.

### 3. The panels follow what she says

Just before a sentence is heard, a `saying` event carries its text and how soon it starts. The page compares it with the
rows it shows (`lib/telling.ts`): the row she's on lights up, the ones to come wait dimmed. The model does nothing for it,
so it also works for the calendar and anything else already on the screen.

### 4. A voice on this computer when hers can't be had

Supertonic 3 (MIT, 129 MB) runs through sherpa-onnx, which is already there for telling voices apart. It makes speech
about four times faster than it plays, on the processor. Out of credits, ElevenLabs is asked again after an hour, or as
soon as its balance shows new ones (looked at once a minute at most, which is free); after any other failure after 30 s. A sentence is never begun in one voice and finished in the other.

*Considered:* Piper and Kokoro (the current sherpa-onnx has no English pronunciation for them), and only ever using
the local voice (hers sounds far better).

### 5. The orb shows her state, not decoration

Thinking gets stronger the longer it takes, work in the background glimmers, a question or an urgent alert makes it bright
and quick, and from 23:00 to 6:00 it's dim and slow. A protocol sends a wave over every screen and clears the panels Zach
didn't place; ending one runs it backwards. With reduced motion there's no wave.
