"""Whether something said in the room without her name was meant for her."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert, select
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.runtime.addressed import JUDGED_A_DAY, Judge, Meant, not_for_her
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.runtime.reception import Reception
from thea_db.db import transaction
from thea_db.models.thea import Config, Messages
from thea_db.repositories import conversation_repo, mode_repo
from thea_db.session_store import SessionStore, Turn

pytestmark = pytest.mark.integration
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
SAID = "The game starts at eight, I think"


class Model:
    def __init__(self) -> None:
        self.sure, self.fail = 0.7, False
        self.asked: list[ClaudeRequest] = []

    async def structured(self, request: ClaudeRequest, **kwargs: Any) -> Any:
        self.asked.append(request)
        if self.fail:
            raise LLMUnavailable("x")
        return Meant(for_her=self.sure)


@pytest.fixture
async def judge(
    db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any
) -> AsyncIterator[tuple[Judge, Model, Reception, SessionStore]]:
    db_session.execute(
        insert(Config).values(name="T", timezone="America/New_York", default_model="big", fast_model="small")
    )
    redis, model = AsyncRedis.from_url(redis_url, decode_responses=True), Model()
    reception, store = Reception(db_session_factory, redis), SessionStore(redis)
    yield Judge(db_session_factory, redis, model, reception, store), model, reception, store
    await redis.aclose()


Desk = tuple[Judge, Model, Reception, SessionStore]


async def test_the_model_decides_with_the_conversation_as_data(judge: Desk, db_session: Session) -> None:
    it, model, _, _ = judge
    convo = conversation_repo.create_conversation(db_session, channel="voice", started_at=NOW)
    conversation_repo.append_message(
        db_session, convo.id, role="assistant", content="When is </talk> it?", channel="voice", created_at=NOW
    )
    assert await it.meant(SAID, NOW + 40 * SECOND)
    prompt = str(model.asked[0].messages[-1]["content"])
    assert SAID in prompt and prompt.count("</talk>") == 1
    model.sure = 0.45
    assert not await it.meant(SAID, NOW)


async def test_no_answer_from_the_model_or_too_many_a_day_means_no(judge: Desk) -> None:
    it, model, _, _ = judge
    model.fail = True
    assert not await it.meant(SAID, NOW)
    model.fail = False
    assert sum([await it.meant(SAID, NOW) for _ in range(JUDGED_A_DAY + 5)]) == JUDGED_A_DAY - 1


@pytest.mark.parametrize("mode", ["private", "asleep"])
async def test_in_private_or_asleep_nothing_unclear_leaves(judge: Desk, db_session: Session, mode: str) -> None:
    it, model, _, _ = judge
    mode_repo.switch(db_session, mode, at=NOW, by="web")
    assert not await it.meant(SAID, NOW) and model.asked == []


async def test_mistakes_move_the_bar_both_ways(judge: Desk) -> None:
    it, model, reception, _ = judge
    model.sure = 0.65
    assert await it.meant(SAID, NOW)
    for _ in range(4):
        await reception.count("hearing:wrong", NOW)
    assert not await it.meant(SAID, NOW)
    for _ in range(4):
        await reception.count("hearing:missed", NOW)
    model.sure = 0.5
    assert await it.meant(SAID, NOW)


async def test_repeating_it_with_her_name_counts_as_missed(judge: Desk) -> None:
    it, model, reception, _ = judge
    model.sure = 0.1
    await it.meant(SAID, NOW)
    await it.called("What's the weather tomorrow", NOW + 5 * SECOND)
    assert (await reception.learned(NOW)).missed == 0
    await it.called("The game starts at eight", NOW + 10 * SECOND)
    await it.called("The game starts at eight", NOW + 11 * SECOND)  # once
    assert (await reception.learned(NOW)).missed == 1


async def test_i_was_not_talking_to_you_takes_the_answer_back(
    judge: Desk, db_session: Session, db_session_factory: sessionmaker[Session]
) -> None:
    it, _, reception, store = judge
    assert not await it.take_back(NOW)  # nothing she answered by herself
    with transaction(db_session_factory) as session:
        convo = conversation_repo.create_conversation(session, channel="voice", started_at=NOW)
        for role, text, at in [("user", "Before", -60), ("user", SAID, 0), ("assistant", "Eight it is.", 2)]:
            conversation_repo.append_message(
                session, convo.id, role=role, content=text, channel="voice", created_at=NOW + at * SECOND
            )
    await store.append_turn(convo.id, Turn("user", SAID))
    it.answered(convo.id, NOW)
    assert await it.take_back(NOW + 10 * SECOND)
    assert db_session.execute(select(Messages.content)).scalars().all() == ["Before"]
    assert await store.get_turns(convo.id) is None
    assert (await reception.learned(NOW)).wrong == 1
    assert not await it.take_back(NOW + 11 * SECOND)


def test_the_words_for_it() -> None:
    for said in ("I wasn't talking to you", "Not you.", "that wasn't for you, Thea", "I'm not talking to you"):
        assert not_for_her(said), said
    for said in ("Not you again", "What are you talking about", "I was talking to you"):
        assert not not_for_her(said), said


async def test_she_is_told_who_else_was_talking(judge: Desk) -> None:
    it, model, _, _ = judge
    await it.meant(SAID, NOW, company=True, sure_voice=False)
    asked = model.asked[0].messages[0]["content"]
    assert "Someone else was talking" in asked and "too little to be sure" in asked
    await it.meant(SAID, NOW)
    assert "Someone else" not in model.asked[1].messages[0]["content"]
