"""The nightly job: memory upkeep, then the narrative refresh (docs/memory.md).

Each step runs even if the one before it failed; a failed step waits for the next night.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class NightlyStep(Protocol):
    async def run(self, *, now: datetime) -> Any: ...


@dataclass(frozen=True)
class SynthesisReport:
    consolidation: Any
    narrative: Any


class DailySynthesis:
    def __init__(self, consolidator: NightlyStep, narrative: NightlyStep) -> None:
        self._consolidator = consolidator
        self._narrative = narrative

    async def _step(self, name: str, step: NightlyStep, now: datetime) -> Any:
        try:
            return await step.run(now=now)
        except Exception as err:  # type only: errors from the DB or model can carry memory text
            logger.warning("nightly %s failed (%s)", name, type(err).__name__)
            return None

    async def run(self, *, now: datetime) -> SynthesisReport:
        # Consolidation first, so the narrative reads the folded, de-duplicated memories.
        consolidation = await self._step("consolidation", self._consolidator, now)
        narrative = await self._step("narrative", self._narrative, now)
        return SynthesisReport(consolidation, narrative)
