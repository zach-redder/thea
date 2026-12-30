# 0033: She offers the protocol that goes with what he's doing

**Status:** accepted (0.12.0)

## Context

Protocols only started when Zach remembered their names. Jarvis would notice the game and ask.

## Decision

1. **Code decides, not the model.** The desktop app already says which window is in front. It now adds whether that's a game,
   by where the program is installed; the path itself never leaves the bridge. What goes with what stands in the protocol
   (`offer_for`): programs, sites, or "any game". Programs that a protocol opens count too. Zach's own win over the built-in ones.
2. **She asks, she doesn't start it.** One short question, out loud and as a panel with Start and Not now. A yes within two
   minutes, said or typed, runs it through the turn loop like any other protocol. Anything else Zach says takes the question away.
3. **Rarely.** Each once a day, never over a conversation, a recording, do-not-disturb or another protocol. Three in a row that
   weren't taken end it, until Zach starts that one. "Offers a protocol" in Settings turns it off.
4. **Already in it.** When the program is open, the protocol's own "open" steps are left out: Steam mustn't come up over the game.
5. **It ends with what it was for.** A quiet protocol silences her. If Zach has been in something else for ten minutes, one that
   went with a program ends by itself, without bringing windows back. Being away from the keyboard isn't leaving: films are like that.
6. **A "yeah" of an unclear voice counts here**, unlike for approvals (ADR 0025): two syllables say too little to know a voice by,
   and a protocol can only do what's easily undone. A voice known to be someone else's doesn't.

## Consequences

- Only the protocol's name, the day and the count of untaken offers are kept, never a title or program.
- Titles are matched by whole parts ("Dune - Netflix"), so a headline about Netflix is nothing. A site that doesn't sign its titles isn't found.
- A game installed anywhere unusual isn't recognized unless it's named in `offer_for`.
