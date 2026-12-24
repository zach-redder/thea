"""What the extraction pass may ask the writer to do (docs/memory.md#how-its-built-phase-2).

Flat on purpose: one object shape with optional fields keeps the JSON schema simple enough for
structured output on every model tier. The writer checks which fields each op needs.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

OpKind = Literal["remember", "update_fact", "forget", "link"]


class MemoryOp(BaseModel):
    op: OpKind
    content: str | None = Field(
        default=None, description="remember/update_fact: one or two plain sentences about Zach, third person"
    )
    salience: int | None = Field(default=None, description="1 (passing detail) to 5 (life event)")
    memory_id: int | None = Field(default=None, description="update_fact/forget/link: id of an existing memory")
    occurred_on: str | None = Field(default=None, description="YYYY-MM-DD when it happened, if not today")
    related_table: str | None = Field(default=None, description="Entity table from the directory, if it's about one")
    related_id: int | None = Field(default=None, description="Entity id from the directory")


class Extraction(BaseModel):
    summary: str = Field(description="One plain sentence: what this conversation was about")
    operations: list[MemoryOp] = Field(default_factory=list)
