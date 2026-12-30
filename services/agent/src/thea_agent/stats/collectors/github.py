"""Contributions a day, from the same calendar as the green squares."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.integrations.github import GROUP, GitHub
from thea_agent.stats.collectors.base import Collector


class GitHubActivity(Collector):
    group = GROUP
    needs_connection = False
    area, name = "github", "contributions"

    def __init__(self, github: GitHub, session_factory: sessionmaker[Session]) -> None:
        super().__init__(session_factory)
        self._github = github

    @property
    def configured(self) -> bool:
        return self._github.configured

    async def collect(self, days: list[date], now: datetime, tz: ZoneInfo) -> Mapping[date, float]:
        # GitHub's days may not start at local midnight, so the first day of a window can be cut short:
        # ask for two extra and drop them, or a full count would be overwritten by a partial one.
        begin = datetime.combine(days[0] - timedelta(days=2), time(), tz)
        counts = await self._github.contributions(begin, now)
        return {d: float(counts[d]) for d in days if d in counts}
