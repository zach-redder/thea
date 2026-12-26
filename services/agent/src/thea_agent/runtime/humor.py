"""Which of her jokes land (ADR 0031). Learned when a conversation is put into memory, by the same look at it.

A joke Zach laughed at or played along with is kept as a running one, for a while. The ones that fell flat are only
counted. After a conversation in which Zach sounded stressed she leaves jokes out for half a day.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from thea_agent.memory.operations import Jokes
from thea_agent.runtime.reception import AREA, SOURCE
from thea_db.repositories import config_repo, metric_repo, prompts_repo

BIT, STRESS = "bit", "stress"
MOST_BITS, MAX_BIT_CHARS = 6, 120
WORN_OUT = timedelta(days=45)
EASY_ON = timedelta(hours=12)
LOOKED_BACK = timedelta(days=30)
ENOUGH = 4
LANDED, FLAT = "humor:landed", "humor:flat"


@dataclass(frozen=True)
class Humor:
    bits: tuple[str, ...] = ()  # running jokes, the latest first
    tone: str = ""


def _plain(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum() or c == " ").strip()


def _kept(session: Session) -> list[tuple[str, str, datetime]]:
    found = []
    for name, value in prompts_repo.kept(session, BIT).items():
        bit = json.loads(value)
        found.append((name, str(bit["text"]), datetime.fromisoformat(bit["at"])))
    return sorted(found, key=lambda b: b[2], reverse=True)


def bits(session: Session) -> tuple[str, ...]:
    return tuple(text for _, text, _ in _kept(session))


def learn(session: Session, jokes: Jokes, now: datetime) -> None:
    for text in jokes.landed:
        text = " ".join(text.split())[:MAX_BIT_CHARS]
        if plain := _plain(text):
            name = sha256(plain.encode()).hexdigest()[:12]
            prompts_repo.put_kept(session, BIT, name, json.dumps({"text": text, "at": now.isoformat()}), at=now)
    for name, _, _ in _kept(session)[MOST_BITS:]:
        prompts_repo.remove_kept(session, BIT, name)
    if jokes.stressed:
        prompts_repo.put_kept(session, STRESS, "last", now.isoformat(), at=now)
    tz = _zone(session)
    for what, count in ((LANDED, len(jokes.landed)), (FLAT, max(0, jokes.flat))):
        if count:
            day = now.astimezone(tz).date()
            metric_repo.add(session, area=AREA, name=what, day=day, tz=tz, by=count, source=SOURCE)


def read(session: Session, now: datetime) -> Humor:
    stressed = prompts_repo.kept(session, STRESS).get("last")
    if stressed and now - datetime.fromisoformat(stressed) < EASY_ON:
        return Humor(tone="They sounded stressed a few hours ago. No jokes unless they start.")
    fresh = tuple(text for _, text, at in _kept(session) if now - at < WORN_OUT)
    tz = _zone(session)
    today = now.astimezone(tz).date()
    counts = metric_repo.totals(session, AREA, today - LOOKED_BACK, today + timedelta(days=1), tz)
    landed, flat = counts.get(LANDED, 0), counts.get(FLAT, 0)
    if flat >= ENOUGH and flat > landed:
        return Humor(fresh, "Most of your jokes fell flat lately. Make fewer, and better ones.")
    if landed >= ENOUGH and landed >= 2 * flat:
        return Humor(fresh, "Your jokes have been landing.")
    return Humor(fresh)


def forget(session: Session) -> None:
    for what in (BIT, STRESS):
        for name in prompts_repo.kept(session, what):
            prompts_repo.remove_kept(session, what, name)
    metric_repo.clear(session, AREA, "humor:")


def _zone(session: Session) -> ZoneInfo:
    config = config_repo.get_config(session)
    return ZoneInfo((config.timezone if config else None) or "UTC")
