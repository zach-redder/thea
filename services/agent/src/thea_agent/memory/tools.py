"""Memories during a conversation: "remember that...", "that's not right anymore", "forget that"."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.memory.operations import MemoryOp
from thea_agent.memory.retrieval import Retriever
from thea_agent.memory.writer import MemoryWriter, WriteReport
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo

GROUP = "memory_manage"
MAX_FOUND = 10
PRIVATE = "Private mode is on, so nothing is remembered."


async def write(
    factory: sessionmaker[Session],
    writer: MemoryWriter,
    ops: Sequence[MemoryOp],
    *,
    source: str,
    now: datetime,
    even_private: bool = False,
) -> WriteReport | None:
    """None when private mode kept it from being written."""
    vectors = await writer.embed(ops)

    def run() -> WriteReport | None:
        with transaction(factory) as session:
            config = config_repo.get_config(session)
            if not even_private and config is not None and config.privacy_mode:
                return None
            return writer.apply(session, ops, vectors, source=source, occurred_at=now, now=now)

    return await asyncio.to_thread(run)


def memory_tools(factory: sessionmaker[Session], writer: MemoryWriter, retriever: Retriever) -> list[ToolSpec]:
    async def apply(op: MemoryOp, ctx: ToolContext, *, even_private: bool = False) -> WriteReport:
        source = f"conversation:{ctx.session_id}"
        report = await write(factory, writer, [op], source=source, now=ctx.now, even_private=even_private)
        if report is None:
            raise ToolFailure(PRIVATE)
        if report.dropped:
            raise ToolFailure("There's no such memory. Search for it first.")
        return report

    async def save(args: dict[str, Any], ctx: ToolContext) -> str:
        old = args.get("replaces")
        await apply(
            MemoryOp(
                op="remember" if old is None else "update_fact",
                content=str(args["content"]),
                salience=args.get("importance"),
                memory_id=old,
            ),
            ctx,
        )
        return "Saved."

    async def search(args: dict[str, Any], ctx: ToolContext) -> str:
        found = await retriever.candidates(str(args["query"]), limit=MAX_FOUND)
        return (
            "\n".join(f"#{m.id} {f'{m.occurred_at:%Y-%m-%d} ' if m.occurred_at else ''}{m.content}" for m in found)
            or "Nothing remembered about that."
        )

    async def forget(args: dict[str, Any], ctx: ToolContext) -> str:
        await apply(MemoryOp(op="forget", memory_id=int(args["memory"])), ctx, even_private=True)
        return "Forgotten."

    number = {"type": "integer", "minimum": 1}
    return [
        ToolSpec(
            name="memory_save",
            group=GROUP,
            description=(
                "Remember something now, when Zach asks you to, or correct a memory that's wrong. You don't need it "
                "for what comes up in passing: that's remembered when the conversation ends."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 400,
                        "pattern": r"\S",
                        "description": "One or two plain sentences about him, without naming him.",
                    },
                    "importance": {"type": "integer", "minimum": 1, "maximum": 5, "description": "5: a life event."},
                    "replaces": {**number, "description": "The number of the memory this corrects."},
                },
                "required": ["content"],
            },
            handler=save,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Making a note",
        ),
        ToolSpec(
            name="memory_search",
            outside=False,
            group=GROUP,
            description="Search what you remember about Zach, with each memory's number and date.",
            input_schema={
                "type": "object",
                "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 200, "pattern": r"\S"}},
                "required": ["query"],
            },
            handler=search,
            activity="Thinking back",
        ),
        ToolSpec(
            name="memory_forget",
            group=GROUP,
            description="Forget one memory for good, when Zach asks. Search first for its number.",
            input_schema={"type": "object", "properties": {"memory": number}, "required": ["memory"]},
            handler=forget,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Forgetting that",
        ),
    ]
