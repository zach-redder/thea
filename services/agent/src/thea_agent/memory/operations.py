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
    ask_after: bool = False


class Jokes(BaseModel):
    landed: list[str] = Field(
        default_factory=list,
        description="THEA's jokes they laughed at, quoted back or played along with, a few words each",
    )
    flat: int = Field(default=0, description="How many of THEA's jokes they ignored or were annoyed by")
    stressed: bool = Field(default=False, description="They were clearly stressed, upset or worried")


class Extraction(BaseModel):
    summary: str = Field(description="One plain sentence: what this conversation was about")
    operations: list[MemoryOp] = Field(default_factory=list)
    jokes: Jokes = Field(default_factory=Jokes)


# What the model fills in. One list per operation, each with its own required fields: a flat
# "one shape for every op" schema let a small model mix fields between ops (found by the live test).


class RememberItem(BaseModel):
    content: str = Field(description="One or two plain sentences about them, without naming them")
    salience: int = Field(description="1 (passing detail) to 5 (life event)")
    occurred_on: str | None = Field(default=None, description="YYYY-MM-DD when it happens/happened, if not today")
    related_table: str | None = Field(default=None, description="Directory table, if it's about a directory entry")
    related_id: int | None = Field(default=None, description="Directory id, with related_table")
    ask_after: bool = Field(
        default=False, description="A dated plan still to come that a good friend would ask about once it's over"
    )


class CorrectionItem(BaseModel):
    memory_id: int = Field(description="id of the existing memory that is now wrong")
    content: str = Field(description="The full corrected memory, replacing the old one")
    salience: int | None = Field(default=None, description="1-5; omit to keep the old one")
    occurred_on: str | None = Field(default=None, description="YYYY-MM-DD, if the date changed")


class LinkItem(BaseModel):
    memory_id: int
    related_table: str
    related_id: int


class ExtractionOutput(BaseModel):
    summary: str = Field(description="One plain sentence: what this conversation was about")
    remember: list[RememberItem] = Field(default_factory=list, description="New things worth keeping")
    corrections: list[CorrectionItem] = Field(default_factory=list, description="Existing memories now wrong")
    forget: list[int] = Field(default_factory=list, description="ids of existing memories to forget")
    links: list[LinkItem] = Field(default_factory=list, description="Existing memories about a directory entry")
    jokes: Jokes = Field(default_factory=Jokes, description="How THEA's humor went down")

    def to_extraction(self) -> Extraction:
        ops = [
            *(
                MemoryOp(
                    op="update_fact",
                    memory_id=c.memory_id,
                    content=c.content,
                    salience=c.salience,
                    occurred_on=c.occurred_on,
                )
                for c in self.corrections
            ),
            *(MemoryOp(op="forget", memory_id=i) for i in self.forget),
            *(
                MemoryOp(op="link", memory_id=x.memory_id, related_table=x.related_table, related_id=x.related_id)
                for x in self.links
            ),
            *(
                MemoryOp(
                    op="remember",
                    content=r.content,
                    salience=r.salience,
                    occurred_on=r.occurred_on,
                    related_table=r.related_table,
                    related_id=r.related_id,
                    ask_after=r.ask_after,
                )
                for r in self.remember
            ),
        ]
        return Extraction(summary=self.summary, operations=ops, jokes=self.jokes)

    @classmethod
    def from_extraction(cls, extraction: Extraction) -> ExtractionOutput:
        """The inverse, for tests and fakes that describe results as operations."""
        out = cls(summary=extraction.summary, jokes=extraction.jokes)
        for op in extraction.operations:
            if op.op == "remember":
                out.remember.append(
                    RememberItem(
                        content=op.content or "",
                        salience=op.salience or 3,
                        occurred_on=op.occurred_on,
                        related_table=op.related_table,
                        related_id=op.related_id,
                        ask_after=op.ask_after,
                    )
                )
            elif op.op == "update_fact" and op.memory_id is not None:
                out.corrections.append(
                    CorrectionItem(
                        memory_id=op.memory_id,
                        content=op.content or "",
                        salience=op.salience,
                        occurred_on=op.occurred_on,
                    )
                )
            elif op.op == "forget" and op.memory_id is not None:
                out.forget.append(op.memory_id)
            elif op.op == "link" and op.memory_id is not None and op.related_table and op.related_id is not None:
                out.links.append(
                    LinkItem(memory_id=op.memory_id, related_table=op.related_table, related_id=op.related_id)
                )
        return out
