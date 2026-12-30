"""Opt-in live check of the tool loop against the real API: `uv run pytest -m live -k tool_loop`.

The model is real; the tools are synthetic fakes, so no outside service or personal data is touched.
Proves the tool_use -> tool_result round trip is accepted by the API, and that she uses a read tool
unprompted and leaves a declined write alone. A few cents; run when tools, prompts or models change.
"""

import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.channels.push import Notifier
from thea_agent.core.config import get_settings
from thea_agent.llm.claude_client import ClaudeClient, make_anthropic
from thea_agent.runtime.loop import TurnDone, TurnRunner
from thea_agent.runtime.persona_guard import find_banned
from thea_agent.runtime.preferences import preference_tools
from thea_agent.scheduler.reminders import ReminderBook, reminder_tools
from thea_agent.tools.executor import ApprovalRequested, ToolExecutor
from thea_agent.tools.registry import ToolContext, ToolRegistry, ToolSpec
from thea_db.control_store import ControlStore
from thea_db.models.thea import Config, Tools
from thea_db.repositories import prompts_repo
from thea_db.session_store import SessionStore

pytestmark = [pytest.mark.live, pytest.mark.integration]

MODEL = os.environ.get("THEA_LIVE_MODEL", "claude-sonnet-5-6")


class Recorder:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, args: dict[str, Any], ctx: ToolContext) -> str:
        self.calls.append(args)
        return self.reply


@pytest.fixture
async def redis_async(redis_url: str, redis_client: Redis) -> AsyncIterator[AsyncRedis]:
    client = AsyncRedis.from_url(redis_url, decode_responses=True)
    yield client
    await client.aclose()


async def test_she_uses_a_read_tool_and_leaves_a_declined_write(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_async: AsyncRedis
) -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    db_session.execute(
        insert(Config).values(
            name="THEA", default_model=MODEL, fast_model=MODEL, timezone="UTC", location="Springfield"
        )
    )
    db_session.execute(insert(Tools), [{"name": "get_weather", "enabled": True}, {"name": "notes", "enabled": True}])
    weather = Recorder("Weather for Springfield.\nNow: light snow, -3°C (27°F), wind 12 km/h.")
    note = Recorder("Sent.")
    registry = ToolRegistry(
        [
            ToolSpec(
                "get_weather",
                "get_weather",
                "Current weather and forecast for a place. Omit place for where Zach is.",
                {"type": "object", "properties": {"place": {"type": "string"}}},
                weather,
            ),
            ToolSpec(
                "send_note",
                "notes",
                "Send a short text note to one of Zach's contacts.",
                {
                    "type": "object",
                    "properties": {"to": {"type": "string"}, "text": {"type": "string"}},
                    "required": ["to", "text"],
                },
                note,
                writes=True,
                summarize=lambda a: f"Send {a.get('to')}: {a.get('text')}",
            ),
        ]
    )
    control = ControlStore(redis_async)
    tools = ToolExecutor(
        registry, db_session_factory, control, clock=lambda: datetime.now(UTC), approval_timeout_s=0.5, poll_s=0.05
    )
    runner = TurnRunner(
        session_factory=db_session_factory,
        store=SessionStore(redis_async),
        llm=ClaudeClient(make_anthropic(key.get_secret_value())),
        clock=lambda: datetime.now(UTC),
        tools=tools,
    )

    first = [e async for e in runner.run("Is it cold out right now?", channel=ChannelKind.WEB)]
    done = first[-1]
    assert isinstance(done, TurnDone), done
    assert len(weather.calls) == 1
    assert "-3" in done.reply or "27" in done.reply
    assert find_banned(done.reply) == []

    second = [
        e
        async for e in runner.run(
            "Text Sam that I'm running ten minutes late.", channel=ChannelKind.WEB, session_id=done.session_id
        )
    ]
    final = second[-1]
    assert isinstance(final, TurnDone), final
    assert any(isinstance(e, ApprovalRequested) for e in second)
    assert note.calls == []  # nobody said yes
    assert find_banned(final.reply) == []
    print("\nREPLY 1:", done.reply, "\nREPLY 2:", final.reply)


async def test_she_sets_a_reminder_for_the_right_time(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_async: AsyncRedis
) -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    now = datetime(2026, 12, 25, 2, 0, tzinfo=UTC)  # still the evening of the 24th in New York
    db_session.execute(
        insert(Config).values(name="THEA", default_model=MODEL, fast_model=MODEL, timezone="America/New_York")
    )
    db_session.execute(insert(Tools).values(name="reminders", enabled=True, requires_confirm=False))
    book = ReminderBook(db_session_factory, Notifier(db_session_factory, None))
    control = ControlStore(redis_async)
    runner = TurnRunner(
        session_factory=db_session_factory,
        store=SessionStore(redis_async),
        llm=ClaudeClient(make_anthropic(key.get_secret_value())),
        clock=lambda: now,
        tools=ToolExecutor(ToolRegistry(reminder_tools(book)), db_session_factory, control, clock=lambda: now),
    )
    events = [e async for e in runner.run("Remind me to call the bank tomorrow at 9", channel=ChannelKind.WEB)]
    done = events[-1]
    assert isinstance(done, TurnDone), done
    [reminder] = await book.open()
    assert reminder.due_at == datetime(2026, 12, 25, 14, 0, tzinfo=UTC)
    assert "bank" in reminder.text.lower() and find_banned(done.reply) == []
    print("\nSET:", reminder.text, "\nREPLY:", done.reply)


async def test_a_correction_said_once_is_kept(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_async: AsyncRedis
) -> None:
    key = get_settings().anthropic_api_key
    if key is None:
        pytest.skip("ANTHROPIC_API_KEY not set")
    db_session.execute(insert(Config).values(name="THEA", default_model=MODEL, fast_model=MODEL, timezone="UTC"))
    db_session.execute(insert(Tools).values(name="herself", enabled=True, requires_confirm=False))
    runner = TurnRunner(
        session_factory=db_session_factory,
        store=SessionStore(redis_async),
        llm=ClaudeClient(make_anthropic(key.get_secret_value())),
        clock=lambda: datetime.now(UTC),
        tools=ToolExecutor(
            ToolRegistry(preference_tools(db_session_factory)),
            db_session_factory,
            ControlStore(redis_async),
            clock=lambda: datetime.now(UTC),
        ),
    )
    said = "ok your answers are way too long, keep it shorter"
    done = [e async for e in runner.run(said, channel=ChannelKind.WEB)][-1]
    assert isinstance(done, TurnDone), done
    [kept] = prompts_repo.preferences(db_session)
    assert find_banned(done.reply) == []
    print("\nKEPT:", kept.prompt, "\nREPLY:", done.reply)
    passing = [e async for e in runner.run("what's 12 times 12", channel=ChannelKind.WEB, session_id=done.session_id)]
    assert isinstance(passing[-1], TurnDone)
    assert prompts_repo.preferences(db_session) == [kept]
