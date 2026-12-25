# 0023: Sonnet 5.6 and Haiku 5.5, which always think

**Status:** accepted, 2026-12-25. Updates the measurements in [0010](0010-model-routing-and-latency.md).

## Context

THEA ran on Sonnet 4.6 and Haiku 4.5. Their successors cost less (Sonnet $2/$10
per million tokens instead of $3/$15, Haiku $0.10/$0.50 instead of $1/$5) and
follow instructions better. They also work differently: they decide for
themselves whether to think, refuse a `temperature`, and check that a
conversation sent back to them hasn't been altered.

## Decision

- `default_model` is `claude-sonnet-5-6`, `fast_model` is `claude-haiku-5-5`.
- **Effort instead of temperature.** `low` for talking, `medium` once a turn is
  doing work on the PC and for helpers. `thea.config.temperature` is no longer read.
- **`max_tokens` means the reply.** The client adds `THINKING_ROOM` on top,
  because thinking counts towards the limit and only what's used is paid.
- **Append-only within a turn.** Old screenshots used to be dropped from the
  conversation while she worked. That now breaks the call, so they stay, and the
  growing part is cached instead.
- **What she says between steps** arrives as progress notes in thinking blocks
  (beta `thinking-display-updates`) and is spoken like the rest.
- **A declined request is answered by another model** in the same call
  (`fallbacks: "default"`, beta `server-side-fallback`), Sonnet only.
- **Only greetings and thanks go to the fast model.** On a plain question it
  drifted into whatever it knew about Zach.
- **Guests get the default model.** With the fast one she called Zach "your
  person" and claimed she couldn't tell voices apart.

## Consequences

- First words, measured on the real prompt: about 0.9 s on Sonnet, 0.5 s on Haiku.
- The same text counts as roughly 30% more tokens, which the lower price more
  than covers.
- Going back to a 4.x model needs the old client: it would refuse `effort` or the
  notes.
