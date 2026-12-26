"""Was that said to THEA? From the words alone, on this machine, in no time (docs/ambient-and-home.md).

1 is certainly for her, 0 certainly not. How sure is sure enough depends on the moment, which the listener
knows: right after her answer nearly anything counts, while she's talking only what clearly speaks to her.
"""

from __future__ import annotations

import re

DIRECT, PLAIN, MUTTERED, PASSING, ECHO = 0.95, 0.6, 0.2, 0.1, 0.0
SHORT = 3  # words in an answer that may well repeat hers ("the second one")
ECHO_SHARE = 0.65  # this much of it is what she's saying: it's her, coming back through the speakers

# Said without her name, these are mostly for someone else, or for no one.
_GREETING = {"hello", "hi", "hey", "there", "hiya", "yo"}
_ACKNOWLEDGING = set(
    "oh ah okay ok yeah yep yes yup no nope nah sure right alright all cool nice great good wow huh hm hmm mm mmm mhm"
    " uh um thanks thank you got it fine perfect awesome".split()
)
_LEAD_IN = r"^(?:(?:ok(?:ay)?|so|oh|and|but|um+|uh+|yeah|yes|no|nah|well|please|hey|alright|cool|thanks)\W+)*"
_MUTTERED = re.compile(
    _LEAD_IN + r"(?:where (?:did|do|is|are|was|were) (?:i|my)\b|what (?:was|am|did|do) i\b|what is wrong with"
    r"|why (?:is|does|won'?t|isn'?t|doesn'?t) (?:this|it|that)\b|how did i\b"
    r"|let me (?:just |quickly )?(?!know|see (?:it|that|the)|hear)|let'?s see\b"
    r"|i (?:need|have|should|gotta|forgot|swear)\b"
    r"|i'?(?:ll| will) (?:just|do)\b|come on\b|god\b|jesus\b|damn|shit|fuck|crap|ugh|argh|oops|whoops"
    r"|what the\b|my god)",
    re.IGNORECASE,
)
_TO_HER = re.compile(
    _LEAD_IN + r"(?:wait|hold on|hang on|stop|never ?mind|actually|scratch that|forget (?:it|that)|i meant|that'?s not"
    r"|not that|instead|skip|cancel|pause|resume|open|close|play|turn|put|set|show|tell|remind|add|move|make|find"
    r"|search|look|check|read|write|send|start|call|give|take|go|try|change|switch|remember|explain|repeat|say|type|click"
    r"|scroll|what|when|where|who|which|why|how|is|are|do|does|did|can|could|will|would|should)\b"
    r"|\b(?:can|could|would|will|do|did|are|have) you\b|\byou (?:can|could|should|said|just|were)\b",
    re.IGNORECASE,
)

# What nobody asks a friend, so it's hers without her name, on a call too. Strict: "play the objective", "open the
# door" and "turn left" are for the others in the game.
_MUSIC = r"(?:music|songs?|tracks?|playlists?|album|spotify|beats)"
_APPS = (
    r"(?:spotify|steam|chrome|(?:the |my )?browser|youtube|discord|notion|gmail|netflix|twitch"
    r"|(?:vs|visual studio) code"
    r"|(?:the )?calculator|(?:file )?explorer|(?:my )?(?:downloads|documents|desktop)(?: folder)?|(?:the )?settings)"
)
_MINE = r"(?:my |the )?(?:calendar|schedule|agenda|to-?do list|habits|steps|emails?|inbox|reminders|weather|forecast)"
_FOR_AN_ASSISTANT = re.compile(
    _LEAD_IN
    + r"(?:(?:can|could|would|will) you (?:please )?)?(?:"
    + rf"(?:play|put on|shuffle)\b.{{0,40}}\b{_MUSIC}\b"
    + r"|(?:pause|resume|stop|skip|turn (?:up|down|off)|next|previous)\b(?: (?:this|the|that|my|to|next))*"
    + rf"\s*{_MUSIC}\b"
    + r"|turn (?:the )?(?:volume|music) (?:up|down|off)\b"
    + r"|(?:turn|switch|dim|set|brighten)\b.{0,30}\b(?:lights?|lamps?)\b"
    + rf"|(?:open|launch|close|start)(?: up)? {_APPS}\W*$"
    + r"|remind me (?:to|about|in|at|that|tomorrow)\b|set (?:a|an|the|my) (?:\S+ ){0,3}(?:timer|alarm|reminder)\b"
    + r"|(?:add|put)\b.{1,80}\b(?:to|on|in) my (?:calendar|schedule|to-?do list|shopping list|list|reminders)\b"
    + rf"|(?:what(?:'?s| is| are)|how(?:'?s| is)|show me|read me|check)(?: on| in| up with)? {_MINE}\b"
    + r"|what time is it\b|what(?:'?s| is) the (?:time|date)\b|what day is it\b"
    + r"|take a screenshot\b)",
    re.IGNORECASE,
)


def for_an_assistant(words: str) -> bool:
    """Only she can do that, whoever else is listening."""
    return bool(_FOR_AN_ASSISTANT.match(words.strip().replace("\u2019", "'")))


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("\u2019", "'"))


def _echoes(said: list[str], hers: set[str]) -> bool:
    return len(said) >= 2 and sum(w in hers for w in said) / len(said) >= ECHO_SHARE


def echoes(words: str, her_words: str) -> bool:
    """Whether these are mostly the words she has just been saying."""
    return _echoes(_tokens(words), set(_tokens(her_words)))


def addressed(words: str, *, her_words: str = "", asked_back: bool = False, over_her: bool = False) -> float:
    """`her_words`: what she has just been saying. `asked_back`: and it ended in a question.
    `over_her`: this began while she was still talking, so it can't be an answer yet and may well be her."""
    said = _tokens(words)
    asked_back = asked_back and not over_her
    if not said or set(said) <= _GREETING:
        return ECHO
    answer = asked_back and len(said) <= SHORT
    if not answer and _echoes(said, set(_tokens(her_words))):
        return ECHO
    if set(said) <= _GREETING | _ACKNOWLEDGING:
        return PLAIN if asked_back else PASSING
    if _MUTTERED.match(words.strip()):
        return PLAIN if asked_back else MUTTERED
    return DIRECT if _TO_HER.search(words.strip()) else PLAIN
