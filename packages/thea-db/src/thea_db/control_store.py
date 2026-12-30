"""Redis state shared by the turn loop and the API: pending approvals and the emergency stop.

Approvals: the loop opens one and waits; `POST /approvals/resolve` decides it. The decision is a
SET NX, so exactly one of approve, deny, timeout or stop wins. Everything expires: an approval
nobody answers is denied, never left hanging.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from redis.asyncio import Redis

Decision = Literal["approved", "denied", "timeout", "stopped"]
APPROVAL_KEY_TTL_S = 15 * 60  # well past any wait; only for cleanup
_PENDING_SET = "approvals:pending"
_STOP_KEY = "control:stop_at"


@dataclass(frozen=True)
class PendingApproval:
    id: str
    session_id: int
    tool: str
    summary: str  # one line she wrote: what will happen if he says yes
    arguments: dict[str, Any]
    expires_at: datetime

    def to_json(self) -> str:
        return json.dumps(
            {
                "id": self.id,
                "session_id": self.session_id,
                "tool": self.tool,
                "summary": self.summary,
                "arguments": self.arguments,
                "expires_at": self.expires_at.isoformat(),
            },
            default=str,
        )

    @classmethod
    def from_json(cls, raw: str) -> PendingApproval:
        d = json.loads(raw)
        return cls(
            id=d["id"],
            session_id=int(d["session_id"]),
            tool=d["tool"],
            summary=d["summary"],
            arguments=d["arguments"],
            expires_at=datetime.fromisoformat(d["expires_at"]),
        )


def _approval_key(approval_id: str) -> str:
    return f"approval:{approval_id}"


def _decision_key(approval_id: str) -> str:
    return f"approval:{approval_id}:decision"


class ControlStore:
    """Expects a client created with decode_responses=True."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def open_approval(self, approval: PendingApproval) -> None:
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.set(_approval_key(approval.id), approval.to_json(), ex=APPROVAL_KEY_TTL_S)
            pipe.sadd(_PENDING_SET, approval.id)
            await pipe.execute()

    async def stop_everything(self, at: datetime) -> int:
        """Halts turns at their next step and declines what's waiting for a yes. How many of those there were."""
        await self.request_stop(at)
        cancelled = 0
        for approval in await self.pending_approvals():
            cancelled += await self.decide(approval.id, "stopped")
        return cancelled

    async def decide(self, approval_id: str, decision: Decision) -> bool:
        """True if this decision is the one that counts (the approval exists and was undecided)."""
        if not await self._redis.exists(_approval_key(approval_id)):
            return False
        won = bool(await self._redis.set(_decision_key(approval_id), decision, nx=True, ex=APPROVAL_KEY_TTL_S))
        if won:
            await cast(Any, self._redis.srem(_PENDING_SET, approval_id))
        return won

    async def decision(self, approval_id: str) -> Decision | None:
        return cast(Decision | None, await self._redis.get(_decision_key(approval_id)))

    async def pending_approvals(self, now: datetime | None = None) -> list[PendingApproval]:
        """Undecided approvals still inside their window (one past it is a no, even if nobody recorded it)."""
        now = now or datetime.now(UTC)
        ids = sorted(await cast(Any, self._redis.smembers(_PENDING_SET)))
        out = []
        for approval_id in ids:
            raw = await self._redis.get(_approval_key(approval_id))
            if raw is None:  # expired: tidy the index
                await cast(Any, self._redis.srem(_PENDING_SET, approval_id))
                continue
            approval = PendingApproval.from_json(str(raw))
            if approval.expires_at > now:
                out.append(approval)
        return out

    async def request_stop(self, at: datetime) -> None:
        await self._redis.set(_STOP_KEY, at.isoformat())

    async def stopped_since(self, started_at: datetime) -> bool:
        """Was a stop requested after this piece of work began?"""
        raw = await self._redis.get(_STOP_KEY)
        return raw is not None and datetime.fromisoformat(str(raw)) >= started_at
