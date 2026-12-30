"""The house: plain commands act without the model, doors always ask, and the Home page's endpoints."""

from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import httpx
import pytest
from fake_home_assistant import TOKEN, make_house
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import Engine, insert, select
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.core.config import Settings, get_settings
from thea_agent.core.services import _NoKeyLLM, assemble_services
from thea_agent.integrations.keys import ConnectorKeys
from thea_agent.main import create_app
from thea_db.models.environment import Devices, Rooms
from thea_db.models.thea import Config, ToolCalls, Tools

pytestmark = pytest.mark.integration
AUTH = {"Authorization": "Bearer t"}


@pytest.fixture
def house() -> FastAPI:
    return make_house()


@pytest.fixture
def client(
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    db_engine: Engine,
    redis_url: str,
    redis_client: Any,
    fake_llm: Any,
    house: FastAPI,
) -> Iterator[Callable[..., tuple[TestClient, Any]]]:
    stack = ExitStack()

    def build(*, asks: bool = False, configured: bool = True) -> tuple[TestClient, Any]:
        db_session.execute(insert(Config).values(name="T", default_model="big", fast_model="small"))
        db_session.execute(insert(Tools).values(name="home_control", enabled=True, requires_confirm=asks))
        llm = fake_llm(["From the model."])
        keys = ConnectorKeys(home_assistant=TOKEN, home_assistant_url="http://ha") if configured else ConnectorKeys()
        services = assemble_services(
            engine=db_engine,
            session_factory=db_session_factory,
            redis=AsyncRedis.from_url(redis_url, decode_responses=True),
            llm=llm,
            extraction_llm=_NoKeyLLM(),
            embedder=None,
            http=httpx.AsyncClient(transport=httpx.ASGITransport(house)),
            keys=keys,
        )
        settings = Settings(thea_api_token=SecretStr("t"), environment="test")
        app = create_app(settings, services=services)
        app.dependency_overrides[get_settings] = lambda: settings
        return stack.enter_context(TestClient(app)), llm

    with stack:
        yield build


def say(client: TestClient, text: str, room: str | None = None) -> str:
    response = client.post("/api/v1/chat", json={"message": text, "room": room}, headers=AUTH)
    assert response.status_code == 200
    return str(response.json()["reply"])


@pytest.mark.parametrize(
    ("words", "room", "service", "ids", "reply"),
    [
        ("Lights off.", "office", "light.turn_off", ["light.desk", "light.office_ceiling"], "Office lights off."),
        ("turn on the bedroom lights", None, "light.turn_on", ["light.bedroom_ceiling", "light.bedside"], None),
        ("Can you turn the lights off in the office, please?", None, "light.turn_off", None, "Office lights off."),
        ("turn off the desk lamp", "Bedroom", "light.turn_off", ["light.desk"], "Desk lamp off."),
        ("switch the fan on", "bedroom", "fan.turn_on", ["fan.bedroom"], "Bedroom fan on."),
        ("coffee maker on", None, "switch.turn_on", ["switch.coffee"], "Coffee maker on."),
        ("Movie mode", None, "scene.turn_on", ["scene.movie_mode"], "Movie mode on."),
        ("turn all the lights off", "office", "light.turn_off", None, "All the lights off."),
    ],
)
def test_plain_commands_skip_the_model(
    client: Any, house: FastAPI, words: str, room: str | None, service: str, ids: list[str] | None, reply: str | None
) -> None:
    c, llm = client()
    said = say(c, words, room)
    assert llm.calls == []
    [(called, devices, _)] = house.state.calls
    assert called == service and (ids is None or sorted(devices) == ids)
    assert reply is None or said == reply


def test_numbers(client: Any, house: FastAPI) -> None:
    c, llm = client()
    assert say(c, "Dim the desk lamp to 30%.") == "Desk lamp at 30%."
    assert say(c, "Set the thermostat to 68 degrees") == "Thermostat set to 68."
    assert [(s, d) for s, _, d in house.state.calls] == [
        ("light.turn_on", {"brightness_pct": 30}),
        ("climate.set_temperature", {"temperature": 68}),
    ]
    assert llm.calls == []


def test_an_unclear_target_gets_one_short_question(client: Any, house: FastAPI) -> None:
    c, llm = client()
    assert say(c, "lights off") == "Which room: Bedroom, Living Room or Office? Or all of them?"
    assert say(c, "turn on the lamp", "Hallway") == "Which one: Bedside lamp, Desk lamp or Floor lamp?"
    assert house.state.calls == [] and llm.calls == []


@pytest.mark.parametrize(
    "words",
    [
        "Leaving",  # a scene with a lock in it
        "Mystery",  # a scene that doesn't say what's in it
        "turn off the front door",
        "hold on",
        "what's going on",
        "turn off the lights and lock the door",
        "don't turn off the lights",
        "turn the lights off at 10",
    ],
)
def test_everything_else_is_the_models(client: Any, house: FastAPI, words: str) -> None:
    c, llm = client()
    assert say(c, words, "office") == "From the model."
    assert house.state.calls == [] and len(llm.calls) == 1


def test_with_asking_switched_on_nothing_acts_by_reflex(client: Any, house: FastAPI) -> None:
    c, llm = client(asks=True)
    assert say(c, "lights off", "office") == "From the model."
    assert house.state.calls == [] and len(llm.calls) == 1


def test_a_reflex_is_logged_and_remembered(client: Any, db_session: Session) -> None:
    c, _ = client()
    say(c, "lights off", "office")
    [(tool, status)] = db_session.execute(
        select(Tools.name, ToolCalls.status).join(Tools, Tools.id == ToolCalls.tool_id)
    ).all()
    assert (tool, status) == ("home_control", "done")
    messages = c.get("/api/v1/session", headers=AUTH).json()["messages"]
    assert [m["content"] for m in messages] == ["lights off", "Office lights off."]


def test_a_house_that_does_not_answer_never_blocks_the_conversation(client: Any, house: FastAPI) -> None:
    c, llm = client()
    house.state.down = True
    assert say(c, "lights off", "office") == "From the model."
    assert len(llm.calls) == 1


def test_her_own_device_table_renames_and_moves_things(client: Any, house: FastAPI, db_session: Session) -> None:
    c, _ = client()
    room = db_session.scalar(insert(Rooms).values(name="Studio").returning(Rooms.id))
    db_session.execute(insert(Devices).values(name="Couch lamp", room_id=room, device_address="light.floor"))
    assert say(c, "turn on the couch lamp") == "Couch lamp on."
    assert say(c, "studio lights off") == "Studio lights off."
    assert [ids for _, ids, _ in house.state.calls] == [["light.floor"], ["light.floor"]]


def test_motion_in_one_room_says_where_they_are(client: Any, house: FastAPI) -> None:
    c, _ = client()
    house.state.states["binary_sensor.bedroom_motion"]["state"] = "on"
    assert say(c, "lights on") == "Bedroom lights on."


# --- the Home page


def test_the_page_shows_rooms_and_scenes(client: Any) -> None:
    c, _ = client()
    home = c.get("/api/v1/home", headers=AUTH).json()
    assert home["configured"] and home["problem"] is None
    rooms = {r["name"]: r["devices"] for r in home["rooms"]}
    assert list(rooms) == ["Bedroom", "Hallway", "Living Room", "Office"]
    desk = next(d for d in rooms["Office"] if d["id"] == "light.desk")
    assert (desk["name"], desk["kind"], desk["on"], desk["brightness_percent"]) == ("Desk lamp", "light", True, 100)
    assert next(d for d in rooms["Hallway"] if d["kind"] == "lock")["asks"] is True
    assert {s["name"]: s["asks"] for s in home["scenes"]} == {"Leaving": True, "Movie mode": False, "Mystery": True}


def test_a_tap_acts_and_a_door_needs_a_second_yes(client: Any, house: FastAPI) -> None:
    c, _ = client()

    def act(**body: Any) -> int:
        return int(c.post("/api/v1/home/act", json=body, headers=AUTH).status_code)

    assert act(device="light.desk", action="turn_off") == 200
    assert act(device="lock.front", action="unlock") == 409
    assert act(device="scene.leaving", action="turn_on") == 409
    assert [s for s, _, _ in house.state.calls] == ["light.turn_off"]
    assert act(device="lock.front", action="unlock", confirmed=True) == 200
    assert act(device="light.nope", action="turn_off") == 422
    assert act(device="light.desk", action="unlock", confirmed=True) == 422
    assert c.post("/api/v1/home/act", json={"device": "light.desk", "action": "turn_on"}).status_code == 401


def test_the_page_without_a_house(client: Any, house: FastAPI) -> None:
    c, _ = client(configured=False)
    assert c.get("/api/v1/home", headers=AUTH).json()["configured"] is False


def test_the_page_when_the_house_is_down(client: Any, house: FastAPI) -> None:
    c, _ = client()
    house.state.down = True
    home = c.get("/api/v1/home", headers=AUTH).json()
    assert home["configured"] and home["problem"] and home["rooms"] == []
