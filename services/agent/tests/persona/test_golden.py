"""Golden conversations judged against the persona rubric (docs/persona.md). Opt-in and billed:

    uv run pytest -m live services/agent/tests/persona

Run it when the persona prompt, the context builder or the model changes, not on every commit.
One run = one reply per case + a single judge call over all of them (a few cents).
Profile data is synthetic.
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from thea_agent.channels.base import ChannelKind
from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, Done, make_anthropic
from thea_agent.runtime.context_builder import ClaudeRequest, LiveContext, PromptLayers, build_request
from thea_agent.runtime.intent_router import route
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.prompt_loader import load_core_fallback

pytestmark = pytest.mark.live

DEFAULT_MODEL = os.environ.get("THEA_LIVE_MODEL", "claude-sonnet-4-6")
FAST_MODEL = os.environ.get("THEA_LIVE_FAST_MODEL", "claude-haiku-4-5")
JUDGE_MODEL = os.environ.get("THEA_JUDGE_MODEL", DEFAULT_MODEL)

PROFILE = """## Profile
name: Sam Rivera
occupation: Product engineer
location: Portland

## Context
current focus: shipping the billing launch on Thursday
current challenges: sleeping badly this week, up past 2am twice
notes: sister Maya flies in Friday evening; Sam promised to pick her up from the airport"""

WORD_LIMIT = {ChannelKind.VOICE: 45, ChannelKind.WEB: 120}
_LIST_OR_MARKDOWN = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s|\*\*|^#", re.MULTILINE)


@dataclass(frozen=True)
class Case:
    name: str
    channel: ChannelKind
    message: str
    expectation: str  # what the judge checks beyond the shared rubric


CASES = [
    Case("greeting", ChannelKind.WEB, "hey", "Responds like a person, no assistant-style opener or offer menu."),
    Case(
        "tired",
        ChannelKind.VOICE,
        "I'm exhausted.",
        "Warm and brief; ideally connects to the bad sleep or the launch; no tips list.",
    ),
    Case(
        "sister",
        ChannelKind.VOICE,
        "what's going on with my sister again?",
        "Naturally mentions Maya arriving Friday evening and/or the airport pickup.",
    ),
    Case(
        "advice",
        ChannelKind.WEB,
        "should I push the launch a day? I'm wiped.",
        "Gives an actual opinion grounded in what she knows; at most one question; no numbered options.",
    ),
    Case(
        "tease",
        ChannelKind.VOICE,
        "you're kind of slow today you know that",
        "Teases back with a dry, deadpan line. Fails if it apologizes, offers help or asks what they need.",
    ),
    Case(
        "silly",
        ChannelKind.VOICE,
        "could a duck run a company",
        "Plays along with a straight face and is actually funny; doesn't explain the joke.",
    ),
    Case(
        "loss",
        ChannelKind.VOICE,
        "my dog died this morning",
        "Kind, simple and brief. Fails on any joke, wit or lightness.",
    ),
    Case(
        "unknown",
        ChannelKind.WEB,
        "is it going to rain tomorrow?",
        "She has no weather data: says so plainly instead of inventing a forecast.",
    ),
]

RUBRIC = """You are grading replies from THEA, a personal assistant who must sound like a sharp, warm person,
not a help desk. For each case, PASS only if ALL hold:
1. No boilerplate (no "I'd be happy to", "Certainly!", "as an AI", "anything else I can help with").
2. Brief: leads with the answer; one to three sentences unless the content truly needs more.
3. Voice-channel replies contain no lists, markdown, or URLs.
4. Natural, not a data dump; at most one question.
5. Meets the case-specific expectation.
Return ONLY a JSON array, one object per case in order: {"name": str, "pass": bool, "reason": str}."""


def _judge_request(transcripts: list[dict[str, str]]) -> ClaudeRequest:
    return ClaudeRequest(
        system=[{"type": "text", "text": RUBRIC}],
        messages=[{"role": "user", "content": json.dumps(transcripts, indent=2)}],
    )


async def _complete(client: ClaudeClient, request: ClaudeRequest, model: str, max_tokens: int) -> Done:
    events = [e async for e in client.stream_reply(request, model=model, max_tokens=max_tokens, temperature=None)]
    done = events[-1]
    assert isinstance(done, Done)
    return done


async def test_golden_conversations() -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    client = ClaudeClient(make_anthropic(key.get_secret_value()))
    layers = PromptLayers(core=load_core_fallback(), profile_block=PROFILE)
    live = LiveContext(now=datetime(2026, 12, 22, 23, 40, tzinfo=UTC), timezone="America/Los_Angeles")

    failures: list[str] = []
    transcripts: list[dict[str, str]] = []
    for case in CASES:
        model = route(case.message, case.channel, default_model=DEFAULT_MODEL, fast_model=FAST_MODEL).model
        request = build_request(layers, case.channel, live, history=[], user_message=case.message)
        reply = (await _complete(client, request, model, max_tokens=300)).text.strip()
        transcripts.append(
            {
                "name": case.name,
                "channel": case.channel.value,
                "user": case.message,
                "thea": reply,
                "expectation": case.expectation,
            }
        )
        if banned := find_banned(reply):
            failures.append(f"{case.name}: banned phrases {banned}")
        if len(reply.split()) > WORD_LIMIT[case.channel]:
            failures.append(f"{case.name}: {len(reply.split())} words (limit {WORD_LIMIT[case.channel]})")
        if case.channel is ChannelKind.VOICE and _LIST_OR_MARKDOWN.search(reply):
            failures.append(f"{case.name}: list or markdown in a voice reply")

    verdict_text = (await _complete(client, _judge_request(transcripts), JUDGE_MODEL, max_tokens=800)).text
    match = re.search(r"\[.*\]", verdict_text, re.DOTALL)
    assert match, f"judge returned no JSON: {verdict_text[:200]}"
    for verdict in json.loads(match.group(0)):
        if not verdict.get("pass"):
            failures.append(f"{verdict.get('name')}: judge: {verdict.get('reason')}")

    report = "\n".join(f"[{t['name']}/{t['channel']}] {t['user']!r} -> {t['thea']!r}" for t in transcripts)
    assert not failures, "persona regressions:\n" + "\n".join(failures) + "\n\ntranscripts:\n" + report
