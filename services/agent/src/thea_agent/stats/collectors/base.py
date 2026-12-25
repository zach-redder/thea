"""What every collector shares: whether it may run now, and saving what it found."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.stats.habits import zone
from thea_db.db import transaction
from thea_db.repositories import config_repo, metric_repo, tool_repo

Found = Mapping[tuple[str, str, str | None], Mapping[date, float | None]]  # (area, name, unit) -> day -> value

DAYS = 7  # re-read every time: late changes and days the server was off correct themselves


class Collector:
    group: str
    needs_connection: bool
    area: str
    name: str
    unit: str | None = None
    source: str | None = None  # None: the area's own name
    days_back = DAYS

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._factory = session_factory

    @property
    def configured(self) -> bool:
        return True

    async def collect(self, days: list[date], now: datetime, tz: ZoneInfo) -> Mapping[date, float]:
        raise NotImplementedError

    async def measure(self, days: list[date], now: datetime, tz: ZoneInfo) -> Found:
        """Everything to save; override it when one account gives several numbers."""
        return {(self.area, self.name, self.unit): await self.collect(days, now, tz)}

    def _allowed(self, session: Session) -> bool:
        config = config_repo.get_config(session)
        group = tool_repo.tool_groups(session).get(self.group)
        on = group is not None and group.enabled and (group.connected or not self.needs_connection)
        return on and not (config is not None and config.privacy_mode)

    async def run(self, now: datetime) -> None:
        def start() -> ZoneInfo | None:
            with transaction(self._factory) as session:
                return zone(session) if self._allowed(session) else None

        tz = await asyncio.to_thread(start) if self.configured else None
        if tz is None:
            return
        today = now.astimezone(tz).date()
        found = await self.measure([today - timedelta(days=n) for n in range(self.days_back - 1, -1, -1)], now, tz)

        def save() -> None:
            with transaction(self._factory) as session:
                if not self._allowed(session):  # switched off while the account was answering
                    return
                for (area, name, unit), by_day in found.items():
                    source = self.source or area
                    for day, value in sorted(by_day.items()):
                        if value is not None:
                            metric_repo.put(
                                session, area=area, name=name, day=day, tz=tz, value=value, unit=unit, source=source
                            )

        await asyncio.to_thread(save)
