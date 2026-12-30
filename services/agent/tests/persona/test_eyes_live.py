"""What she makes of seeing somebody. Opt-in and billed: when eyes.md changes. The pictures are MediaPipe's own samples.

uv run pytest -m live -s services/agent/tests/persona/test_eyes_live.py
"""

import base64
import io
from datetime import UTC, datetime, time
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from PIL import Image

from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, make_anthropic
from thea_agent.runtime.companion import Situation
from thea_agent.runtime.context_builder import PromptLayers
from thea_agent.runtime.eyes import Eyes, Sight
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.prompt_loader import load_core_fallback
from thea_contracts import Still, VisionEvent
from thea_db.repositories.config_repo import ConfigSnapshot

from .test_golden import DEFAULT_MODEL, FAST_MODEL, PROFILE

pytestmark = pytest.mark.live
SAMPLES = "https://storage.googleapis.com/mediapipe-assets/"
NOW = datetime(2026, 12, 22, 22, 40, tzinfo=UTC)
SNOW = "Weather: 24 F now, heavy snow from 18:00"
SCENES = {
    "suit, dinner ahead": (
        "business-person.png",
        "changed",
        [SNOW, "Today 19:00: dinner with the design team, formal"],
    ),
    "suit, nothing on": ("portrait.jpg", "came", [SNOW]),
    "yoga": ("pose.jpg", "moved", ["Weather: 65 F, clear", "Today 18:00: yoga class downtown"]),
    "standing about": ("male_full_height_hands.jpg", "came", ["Weather: 65 F, clear"]),
}


def picture(*names: str) -> str:
    sheets = []
    for name in names:
        with Image.open(io.BytesIO(httpx.get(SAMPLES + name, timeout=20).content)) as found:
            sheet = found.convert("RGB")
            sheet.thumbnail((600, 768))
            sheets.append(sheet)
    both = Image.new("RGB", (sum(s.width for s in sheets), max(s.height for s in sheets)))
    left = 0
    for sheet in sheets:
        both.paste(sheet, (left, 0))
        left += sheet.width
    out = io.BytesIO()
    both.save(out, "JPEG", quality=80)
    return base64.b64encode(out.getvalue()).decode()


async def look(image: str, label: Any, ahead: list[str], model: str) -> Sight:
    key = get_settings().anthropic_api_key
    assert key is not None
    config = MagicMock(spec=ConfigSnapshot, timezone="America/New_York", location=None)
    config.do_not_disturb_start = config.do_not_disturb_end = time(0)
    companion = MagicMock(remarks=[])
    eyes = Eyes(
        companion,
        AsyncMock(),
        ClaudeClient(make_anthropic(key.get_secret_value())),
        AsyncMock(),
        MagicMock(),
        due=AsyncMock(return_value=False),
        clock=lambda: NOW,
        knows=AsyncMock(return_value=ahead),
    )
    situation = Situation(config, PromptLayers(load_core_fallback(), PROFILE), [])
    request = await eyes._request(config, situation, VisionEvent(label=label), Still(image=image), NOW)
    sight = await eyes._ask(request, model)
    assert sight is not None
    return sight


@pytest.mark.parametrize("scene", SCENES)
async def test_one_person(scene: str) -> None:
    name, label, ahead = SCENES[scene]
    image = picture(name)
    for model in (FAST_MODEL, DEFAULT_MODEL):
        sight = await look(image, label, ahead, model)
        print(f"\n{scene} [{model}] {sight.note!r}\n   {sight.matters}: {sight.text}")
        if model == FAST_MODEL:
            continue  # it only decides whether to look closer; wrong now and then, she's quiet
        assert sight.alone and sight.wearing and not find_banned(sight.text)
        assert not any(w in sight.text.lower() for w in ("i see", "i notice", "i can see", "looks like you"))


async def test_two_people_and_she_looks_away() -> None:
    sight = await look(picture("portrait.jpg", "male_full_height_hands.jpg"), "came", [], FAST_MODEL)
    assert not sight.alone and not sight.note and not sight.text
