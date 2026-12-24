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

DAYS = 7  # re-read every time: late changes and days the server was off correct themselves


class Collector:
    group: str
    needs_connection: bool
    area: str
    name: str
    unit: str | None = None

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._factory = session_factory

    @property
    def configured(self) -> bool:
        return True

    async def collect(self, days: list[date], now: datetime, tz: ZoneInfo) -> Mapping[date, float]:
        raise NotImplementedError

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
        found = await self.collect([today - timedelta(days=n) for n in range(DAYS - 1, -1, -1)], now, tz)

        def save() -> None:
            with transaction(self._factory) as session:
                if not self._allowed(session):  # switched off while the account was answering
                    return
                for day, value in sorted(found.items()):
                    metric_repo.put(
                        session,
                        area=self.area,
                        name=self.name,
                        day=day,
                        tz=tz,
                        value=value,
                        unit=self.unit,
                        source=self.area,
                    )

        await asyncio.to_thread(save)
