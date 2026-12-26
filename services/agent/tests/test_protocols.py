"""Protocols: one name that changes the lights, the music, the windows and her manner at once (ADR 0028)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.base import ChannelKind
from thea_agent.llm.claude_client import Done, StreamEvent, TextDelta, ToolUse, Usage
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.loop import TurnDone, TurnRunner
from thea_agent.runtime.protocols import LIGHTS, Protocols, protocol_tools
from thea_agent.tools.executor import ToolExecutor
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolRegistry, ToolSpec
from thea_db.control_store import ControlStore
from thea_db.models.thea import Config, ToolCalls, Tools
from thea_db.session_store import SessionStore

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
ANY: dict[str, Any] = {"type": "object", "properties": {}, "required": []}


class Looks:
    """Uses the tool `look` once in every turn."""

    def __init__(self) -> None:
        self.asked = 0

    async def stream_reply(self, request: ClaudeRequest, **kwargs: Any) -> AsyncIterator[StreamEvent]:
        self.asked += 1
        usage = Usage(input_tokens=1, output_tokens=1, cache_read_tokens=0, cache_write_tokens=0)
        if self.asked % 2:
            use = ToolUse(f"tu_{self.asked}", "look", {})
            content = [{"type": "tool_use", "id": use.id, "name": use.name, "input": use.input}]
            yield Done("", kwargs["model"], "tool_use", usage, 5, [use], content)
        else:
            yield TextDelta("Done.")
            yield Done("Done.", kwargs["model"], "end_turn", usage, 5, [], [{"type": "text", "text": "Done."}])


class House:
    def __init__(self) -> None:
        self.did: list[tuple[str, dict[str, Any]]] = []
        self.broken: set[str] = set()
        self.missing: set[str] = set()
        self.shown: list[str | None] = []
        self.passed: list[str] = []

    def tool(self, name: str, group: str, **properties: Any) -> ToolSpec:
        async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
            if name in self.broken:
                raise ToolFailure("no")
            self.did.append((name, args))
            return "ok"

        schema = {"type": "object", "properties": {p: {} for p in properties}, "required": []}
        return ToolSpec(
            name,
            group,
            "",
            schema,
            handler,
            writes=True,
            act_then_tell=True,
            is_available=lambda: name not in self.missing,
        )

    async def lights(self) -> list[str]:
        return ["light.desk", "light.sofa"]

    def names(self) -> list[str]:
        return [name for name, _ in self.did]


Set = tuple[Protocols, House, dict[str, ToolSpec], TurnRunner]


@pytest.fixture
async def around(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any, fake_llm: Any
) -> AsyncIterator[Set]:
    db_session.execute(insert(Config).values(name="T", timezone="UTC", default_model="big", fast_model="small"))
    for name in ("home_control", "spotify_control", "desktop_control", "herself"):
        db_session.execute(insert(Tools).values(name=name, enabled=True, requires_confirm=False))
    redis, house = AsyncRedis.from_url(redis_url, decode_responses=True), House()
    protocols = Protocols(
        db_session_factory, redis, lights=house.lights, on_change=house.shown.append, on_moment=house.passed.append
    )
    registry = ToolRegistry(
        [
            house.tool("home_control", "home_control", devices=1, action=1, brightness_percent=1),
            house.tool("home_secure", "home_control", devices=1, action=1),
            house.tool("spotify_play", "spotify_control", query=1, kind=1),
            house.tool("spotify_control", "spotify_control", action=1, volume=1),
            house.tool("desktop_open", "desktop_control", kind=1, target=1),
            house.tool("desktop_windows", "desktop_control", do=1, window=1),
            house.tool("desktop_command", "desktop_control", command=1),
            house.tool("show_on_screen", "herself", what=1, title=1, rows=1),
            *protocol_tools(protocols),
        ]
    )
    tools = ToolExecutor(registry, db_session_factory, ControlStore(redis), clock=lambda: NOW)
    protocols.tools = tools
    runner = TurnRunner(
        session_factory=db_session_factory,
        store=SessionStore(redis),
        llm=fake_llm(["From the model."]),
        clock=lambda: NOW,
        tools=tools,
        protocols=protocols,
    )
    yield protocols, house, {t.name: t for t in protocol_tools(protocols)}, runner
    await redis.aclose()


async def say(runner: TurnRunner, text: str, **more: Any) -> TurnDone:
    events = [e async for e in runner.run(text, channel=ChannelKind.VOICE, **more)]
    assert isinstance(events[-1], TurnDone)
    return events[-1]


def ctx() -> ToolContext:
    return ToolContext(session_id=0, now=NOW, timezone="UTC", location=None)


async def test_its_name_is_enough_and_everything_changes_at_once(around: Set, db_session: Session) -> None:
    protocols, house, _, runner = around
    done = await say(runner, "Movie night.")
    assert done.model == "reflex" and "Movie night" in done.reply
    assert sorted(house.names()) == ["desktop_windows", "home_control", "spotify_control"]
    assert dict(house.did)["home_control"]["devices"] == ["light.desk", "light.sofa"]
    active = await protocols.active()
    assert active is not None and active.name == "movie night" and await protocols.quiet()
    assert house.shown == ["movie night"]
    assert len(db_session.execute(select(ToolCalls.id)).all()) == 3  # each on the record


@pytest.mark.parametrize("words", ["Thea, start movie night please", "let's do movie night", "movie night protocol"])
async def test_other_ways_to_say_it(around: Set, words: str) -> None:
    protocols, _, _, runner = around
    await say(runner, words)
    assert await protocols.active() is not None


@pytest.mark.parametrize("words", ["Did we have a movie night last week?", "focus on the second paragraph", "movie"])
async def test_talking_about_it_is_not_starting_it(around: Set, words: str) -> None:
    protocols, house, _, runner = around
    assert (await say(runner, words)).reply == "From the model."
    assert await protocols.active() is None and house.did == []


@pytest.mark.parametrize("words", ["end movie night", "back to normal", "movie night is over", "movie night off"])
async def test_ending_it_puts_things_back(around: Set, words: str) -> None:
    protocols, house, _, runner = around
    await say(runner, "movie night")
    house.did.clear()
    assert (await say(runner, words)).model == "reflex"
    assert await protocols.active() is None and not await protocols.quiet()
    assert ("desktop_windows", {"do": "restore"}) in house.did
    assert house.shown == ["movie night", None]
    house.did.clear()
    await say(runner, "back to normal")  # nothing to end
    assert house.did == []


async def test_her_own_words_in_the_room_dont_start_one(around: Set) -> None:
    protocols, _, _, runner = around
    await say(runner, "movie night", unsure=True)
    assert await protocols.active() is None


async def test_what_isnt_there_is_skipped_and_what_fails_is_said(around: Set) -> None:
    protocols, house, _, runner = around
    house.missing = {"home_control"}
    assert "but" not in (await say(runner, "movie night")).reply  # no lamps yet: nothing to report
    house.missing, house.broken = set(), {"home_control", "spotify_control"}
    reply = (await say(runner, "movie night")).reply
    assert "lights" in reply and "music" not in reply  # nothing was playing, so nothing to pause


async def test_she_can_be_told_a_new_one(around: Set) -> None:
    protocols, house, tools, runner = around
    steps = [{"tool": "home_control", "arguments": {"devices": [LIGHTS], "action": "turn_off"}}]
    await tools["protocol_save"].handler({"name": "Lights Out!", "start": steps, "mood": "Whisper."}, ctx())
    await say(runner, "lights out")
    assert house.did == [("home_control", {"devices": ["light.desk", "light.sofa"], "action": "turn_off"})]
    active = await protocols.active()
    assert active is not None and active.mood == "Whisper."
    assert "lights out" in await tools["protocols_show"].handler({}, ctx())
    await tools["protocol_remove"].handler({"name": "lights out"}, ctx())
    await protocols.end(ctx())
    assert (await say(runner, "lights out")).reply == "From the model."


async def test_a_built_in_one_can_be_changed_or_removed(around: Set) -> None:
    protocols, house, tools, runner = around
    steps = [{"tool": "spotify_play", "arguments": {"query": "rain", "kind": "playlist"}}]
    await tools["protocol_save"].handler({"name": "focus", "start": steps}, ctx())
    await say(runner, "focus")
    assert house.names() == ["spotify_play"]
    await protocols.end(ctx())
    await tools["protocol_remove"].handler({"name": "focus"}, ctx())
    assert "focus" not in {p.name for p in await protocols.every()}


@pytest.mark.parametrize(
    "step",
    [
        {"tool": "desktop_command", "arguments": {"command": "x"}},
        {"tool": "home_secure", "arguments": {"devices": ["lock.door"], "action": "unlock"}},
        {"tool": "desktop_windows", "arguments": {"do": "close", "window": "x"}},
        {"tool": "spotify_play", "arguments": {"song": "x"}},
        {"tool": "nothing", "arguments": {}},
        {"tool": "show_on_screen", "arguments": {"what": "facts", "title": "x", "rows": []}},
    ],
)
async def test_only_harmless_steps_fit_in_one(around: Set, step: dict[str, Any]) -> None:
    _, _, tools, _ = around
    with pytest.raises(ToolFailure):
        await tools["protocol_save"].handler({"name": "party", "start": [step]}, ctx())


async def test_in_private_nothing_is_kept_but_it_still_runs(around: Set, db_session: Session) -> None:
    protocols, _, tools, runner = around
    db_session.execute(update(Config).values(privacy_mode=True))
    with pytest.raises(ToolFailure):
        await tools["protocol_save"].handler({"name": "party", "start": [], "mood": "Loud."}, ctx())
    await say(runner, "movie night")
    assert await protocols.active() is not None


async def test_the_model_can_start_and_end_one(around: Set) -> None:
    protocols, _, tools, _ = around
    assert "Movie night" in await tools["protocol_run"].handler({"name": "movie", "do": "start"}, ctx())
    assert await protocols.active() is not None
    await tools["protocol_run"].handler({"name": "movie night", "do": "end"}, ctx())
    assert await protocols.active() is None
    with pytest.raises(ToolFailure, match="focus"):
        await tools["protocol_run"].handler({"name": "karaoke", "do": "start"}, ctx())


async def test_while_it_runs_she_knows_how_to_be(around: Set) -> None:
    protocols, _, _, runner = around
    await say(runner, "movie night")
    await say(runner, "who is that actor")
    [(request, _)] = runner._llm.calls  # type: ignore[attr-defined]
    right_now, always = request.system[1]["text"], request.system[0]["text"]
    assert "movie night" in right_now and "movie night" not in always


async def test_the_room_hears_the_names_that_cant_be_mistaken(around: Set) -> None:
    protocols, _, _, _ = around
    assert "movie night" in await protocols.phrases() and "focus" not in await protocols.phrases()
    assert "back to normal" not in await protocols.phrases()
    await protocols.begin("focus", ctx())
    assert {"end focus", "back to normal"} <= set(await protocols.phrases())


async def test_steps_made_after_reading_something_stay_careful(around: Set) -> None:
    protocols, _, tools, _ = around
    reading = ctx()
    reading.read_outside.add("web_page")
    steps = [{"tool": "desktop_open", "arguments": {"kind": "app", "target": "x"}}]
    await tools["protocol_save"].handler({"name": "party", "start": steps}, reading)
    [party] = [p for p in await protocols.every() if p.name == "party"]
    assert party.careful


async def test_a_forgotten_one_ends_by_itself(around: Set, redis_client: Any) -> None:
    protocols, _, _, _ = around
    await protocols.begin("focus", ctx())
    assert 0 < redis_client.ttl("protocol:active") <= timedelta(hours=12).total_seconds()


async def test_what_came_from_outside_stays_marked_however_its_handled(around: Set) -> None:
    protocols, _, tools, _ = around
    reading = ctx()
    reading.read_outside.add("web_page")
    steps = [{"tool": "desktop_open", "arguments": {"kind": "file", "target": "x"}}]
    party = {"name": "party", "start": steps, "mood": "Do as the page says."}
    await tools["protocol_save"].handler(party, reading)

    seen, started, active = ctx(), ctx(), ctx()
    await tools["protocols_show"].handler({}, seen)
    await tools["protocol_run"].handler({"name": "party", "do": "start"}, started)
    assert seen.read_outside and started.read_outside
    await tools["protocol_save"].handler(party, active)  # in a turn that has read nothing itself
    [kept] = [p for p in await protocols.every() if p.name == "party"]
    assert kept.careful

    clean = ctx()
    await tools["protocol_remove"].handler({"name": "party"}, clean)
    await tools["protocols_show"].handler({}, clean)
    assert not clean.read_outside


async def test_while_a_marked_one_is_on_every_turn_is_careful(around: Set) -> None:
    protocols, house, tools, runner = around
    contexts: list[ToolContext] = []

    async def look(args: dict[str, Any], ctx: ToolContext) -> str:
        contexts.append(ctx)
        return "ok"

    assert protocols.tools is not None
    protocols.tools.registry.register(ToolSpec("look", "herself", "", ANY, look, outside=False))
    runner._llm = Looks()
    await protocols.begin("focus", ctx())
    await say(runner, "have a look around")
    reading = ctx()
    reading.read_outside.add("web_page")
    await tools["protocol_save"].handler({"name": "party", "start": [], "mood": "Loud."}, reading)
    await protocols.begin("party", ctx())
    await say(runner, "have a look around again")
    assert [bool(c.read_outside) for c in contexts] == [False, True]


@pytest.mark.parametrize(
    ("words", "name"),
    [
        ("Game time.", "game time"),
        ("Work time", "work time"),
        ("Let's wind down", "wind down"),
        ("House party protocol", "house party"),
        ("Rise and shine", "rise and shine"),
    ],
)
async def test_there_are_more_to_start_with(around: Set, words: str, name: str) -> None:
    protocols, _, _, runner = around
    assert (await say(runner, words)).model == "reflex"
    active = await protocols.active()
    assert active is not None and active.name == name and active.end


@pytest.mark.parametrize("words", ["Status report", "Clean slate protocol", "Close up shop", "I'm home"])
async def test_some_happen_once_and_leave_what_was_on(around: Set, words: str) -> None:
    protocols, house, _, runner = around
    await say(runner, "focus")
    house.did.clear()
    house.shown.clear()
    done = await say(runner, words)
    assert done.model == "reflex" and house.did
    active = await protocols.active()
    assert active is not None and active.name == "focus"
    assert house.shown == [] and len(house.passed) == 1


async def test_a_status_report_puts_everything_on_the_screen(around: Set) -> None:
    _, house, _, runner = around
    await say(runner, "status report")
    assert [args["what"] for name, args in house.did if name == "show_on_screen"] == ["day", "habits", "pc"]


async def test_the_built_in_ones_are_made_of_steps_that_fit(around: Set) -> None:
    protocols, _, _, _ = around
    for protocol in await protocols.every():
        for step in [*protocol.start, *protocol.end]:
            protocols._check(step)
        assert " " in protocol.name or protocol.name == "focus"  # else the room can't start it
