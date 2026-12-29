"""The morning brief: once a day, at the time Zach chose, from what the Today page knows."""

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import insert
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.channels.push import Note
from thea_agent.core.config import Settings
from thea_agent.focus.tasks import Task
from thea_agent.scheduler.brief import WINDOW, MorningBrief, words
from thea_agent.stats.aggregators import HabitStats
from thea_agent.stats.habits import Habit
from thea_agent.stats.today import Agenda, AgendaItem, Today
from thea_db.models.thea import Config
from thea_db.repositories import config_repo, mode_repo
from thea_db.repositories.reminder_repo import Reminder

pytestmark = pytest.mark.integration
DAY = date(2026, 12, 28)
SEVEN = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)  # 07:00 in New York


def event(title: str, hour: int) -> AgendaItem:
    start = datetime(2026, 12, 28, hour, 30, tzinfo=UTC)
    return AgendaItem(title, start, start + timedelta(hours=1), False, None)


def today(agenda: Agenda | None = None, **kwargs: Any) -> Today:
    found: dict[str, Any] = {"habits": [], "news": [], "reminders": [], **kwargs}
    return Today(DAY, "America/New_York", agenda or Agenda("ok"), **found)


class Phone:
    def __init__(self) -> None:
        self.notes: list[Note] = []
        self.devices = 1

    async def notify(self, note: Note, *, ttl_s: int) -> int:
        self.notes.append(note)
        return self.devices


class View:
    async def read(self, now: datetime) -> Today:
        return today(Agenda("ok", [event("Dentist", 15)]))


@pytest.fixture
async def brief(db_session: Session, db_session_factory: sessionmaker[Session], redis_url: str, redis_client: Any):  # type: ignore[no-untyped-def]
    db_session.execute(insert(Config).values(name="T", timezone="America/New_York", morning_brief_at=time(7)))
    redis = AsyncRedis.from_url(redis_url, decode_responses=True)
    phone = Phone()
    yield MorningBrief(View(), phone, db_session_factory, redis), phone
    await redis.aclose()


async def test_tasks_for_today_are_in_it() -> None:
    def task(title: str) -> Task:
        return Task(1, title, None, None, DAY, None, False, None, "open", True, False, "zach", None)

    assert "One task for today: Write the intro." in words(today(tasks=[task("Write the intro")]), imperial=False)
    two = words(today(tasks=[task("Write the intro"), task("Sew the tail")]), imperial=False)
    assert "2 tasks for today, first Write the intro." in two


async def test_it_comes_once_at_the_chosen_time(brief: tuple[MorningBrief, Phone]) -> None:
    job, phone = brief
    await job.fire(SEVEN - timedelta(minutes=1))
    assert phone.notes == []
    await job.fire(SEVEN)
    await job.fire(SEVEN + timedelta(minutes=1))
    [note] = phone.notes
    assert "Dentist" in note.body and note.url == "/today"
    await job.fire(SEVEN + timedelta(days=1))
    assert len(phone.notes) == 2


async def test_a_late_start_still_gets_it_but_not_at_noon(brief: tuple[MorningBrief, Phone]) -> None:
    job, phone = brief
    await job.fire(SEVEN + WINDOW)
    assert phone.notes == []
    await job.fire(SEVEN + WINDOW - timedelta(minutes=1))
    assert len(phone.notes) == 1


async def test_an_unreachable_phone_is_tried_again(brief: tuple[MorningBrief, Phone]) -> None:
    job, phone = brief
    phone.devices = 0
    await job.fire(SEVEN)
    phone.devices = 1
    await job.fire(SEVEN + timedelta(minutes=1))
    await job.fire(SEVEN + timedelta(minutes=2))
    assert len(phone.notes) == 2


@pytest.mark.parametrize("mode", ["asleep", "off"])
async def test_it_waits_while_she_sleeps(brief: tuple[MorningBrief, Phone], db_session: Session, mode: str) -> None:
    job, phone = brief
    mode_repo.switch(db_session, mode, at=SEVEN, by="web")
    await job.fire(SEVEN)
    assert phone.notes == []
    mode_repo.switch(db_session, "active", at=SEVEN, by="web")
    await job.fire(SEVEN + timedelta(minutes=30))
    assert len(phone.notes) == 1


async def test_no_time_means_no_brief(brief: tuple[MorningBrief, Phone], db_session: Session) -> None:
    job, phone = brief
    config_repo.set_morning_brief(db_session, None)
    await job.fire(SEVEN)
    assert phone.notes == []


def test_the_words_say_what_matters_first() -> None:
    habit = Habit(
        1, "Read", None, "daily", HabitStats(due=True, today=None, streak=0, best=0, unit="day", done_30=0, recent=[])
    )
    reminder = Reminder(1, "Call the bank", SEVEN)
    full = words(
        today(
            Agenda("ok", [event("Dentist", 15), event("Lunch", 18)]),
            habits=[habit],
            reminders=[reminder],
            news=["A build failed."],
        ),
        imperial=True,
    )
    assert full.index("Dentist at 10:30 AM") < full.index("Call the bank") < full.index("1 habit")
    assert "1 more" in full and "A build failed." in full
    assert "Dentist at 10:30" in words(today(Agenda("ok", [event("Dentist", 15)])), imperial=False)


def test_an_empty_day_and_a_broken_calendar_sound_different() -> None:
    assert "Nothing on" in words(today(), imperial=True)
    assert "couldn't read your calendar" in words(today(Agenda("unavailable")), imperial=True)
    assert "alendar" not in words(today(Agenda("not_connected")), imperial=True)


def test_an_empty_folder_setting_means_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANSCRIPTS_DIR", "")
    assert Settings().transcripts_dir is None
    monkeypatch.setenv("TRANSCRIPTS_DIR", "notes")
    assert Settings().transcripts_dir == Path("notes")
