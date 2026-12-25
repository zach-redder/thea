"""A written transcript of what's said in the room, only when Zach asks for one (docs/modes-and-commands.md).

The voice service sends sentences as text; no audio reaches this service. Saved as one Markdown file with a
summary. Nothing in it becomes a memory: other people are talking too.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.llm.claude_client import LLMUnavailable
from thea_agent.memory.extraction import StructuredLLM
from thea_agent.runtime.context_builder import ClaudeRequest
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo, mode_repo
from thea_db.repositories.config_repo import ConfigSnapshot
from thea_db.transcript_store import Line, TranscriptStore

logger = logging.getLogger(__name__)

GROUP = "transcripts"
PROMPT_PATH = Path(__file__).with_name("prompts") / "transcript.md"
MAX_LENGTH = timedelta(hours=3)
MAX_SUMMARY_TOKENS = 1500
MAX_SUMMARY_INPUT = 200_000  # characters: more than three hours of talk
MAX_TITLE_CHARS = 60
ECHO_WINDOW = timedelta(seconds=12)
ECHO_SHARE = 0.7  # this much of what the microphone heard is what the PC was playing: the speakers, not a person
SUMMARY_FAILED = "The summary couldn't be written; the words are below."


class TranscriptSummary(BaseModel):
    title: str = Field(description="Three to six plain words")
    summary: str
    actions: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Saved:
    name: str | None  # None: nobody said anything, so there's no file
    summary: str | None = None


@dataclass(frozen=True)
class TranscriptFile:
    name: str
    saved_at: datetime


@cache
def _prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def _flat(text: str) -> str:
    return " ".join(text.split())


def _file_title(title: str) -> str:
    return _flat(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", title))[:MAX_TITLE_CHARS].strip(" .") or "Transcript"


def _once(lines: list[Line]) -> list[Line]:
    """Without headphones the microphone hears the call too; those lines are only kept as the PC's."""
    played = [(line.at, set(re.findall(r"\w+", line.text.lower()))) for line in lines if line.source == "computer"]

    def repeated(line: Line) -> bool:
        said = re.findall(r"\w+", line.text.lower())
        near = set[str]().union(*(words for at, words in played if abs(at - line.at) <= ECHO_WINDOW))
        return len(said) >= 2 and sum(w in near for w in said) / len(said) >= ECHO_SHARE

    return [line for line in lines if line.source == "computer" or not repeated(line)]


class Transcripts:
    def __init__(
        self, store: TranscriptStore, factory: sessionmaker[Session], llm: StructuredLLM, directory: Path
    ) -> None:
        self._store = store
        self._factory = factory
        self._llm = llm
        self._dir = directory
        self._ending = asyncio.Lock()

    async def _config(self) -> ConfigSnapshot | None:
        def read() -> ConfigSnapshot | None:
            with transaction(self._factory) as session:
                return config_repo.get_config(session)

        return await asyncio.to_thread(read)

    @staticmethod
    def _can_hear(config: ConfigSnapshot | None) -> bool:
        return config is not None and config.is_listening and config.mode not in mode_repo.UNREMEMBERED

    async def started(self) -> datetime | None:
        return await self._store.started()

    async def start(self, now: datetime) -> None:
        config = await self._config()
        if config is not None and config.mode == mode_repo.PRIVATE:
            raise ToolFailure("Private mode is on, so nothing is written down.")
        if not self._can_hear(config):
            raise ToolFailure("The room microphones are off. Turn listening on first.")
        if not await self._store.start(now):
            raise ToolFailure("A transcript is already running.")

    async def add(self, text: str, at: datetime, source: str = "room") -> None:
        """Checked for every line, so nothing said after a switch to private gets in."""
        if await self._store.started() is None or not (words := _flat(text)):
            return
        if self._can_hear(await self._config()):
            await self._store.add(words, at, source)

    async def stop(self) -> Saved:
        """Writes the file first and only then lets go of the words."""
        async with self._ending:
            started = await self._store.started()
            if started is None:
                raise ToolFailure("No transcript is running.")
            lines = _once(await self._store.lines())
            if not lines:
                await self._store.clear()
                return Saved(None)
            config = await self._config()
            tz = ZoneInfo((config.timezone if config else None) or "UTC")
            words = "\n".join(
                f"- {n.at.astimezone(tz):%H:%M} {'PC: ' if n.source == 'computer' else ''}{n.text}" for n in lines
            )
            summary = await self._summarize(words, config)
            name = await asyncio.to_thread(self._write, started.astimezone(tz), words, summary)
            await self._store.clear()
            return Saved(name, summary.summary if summary else None)

    async def check(self, now: datetime) -> None:
        """Ends one that was forgotten, or that nobody can hear anymore."""
        started = await self._store.started()
        if started is not None and (now - started >= MAX_LENGTH or not self._can_hear(await self._config())):
            await self.stop()

    async def _summarize(self, words: str, config: ConfigSnapshot | None) -> TranscriptSummary | None:
        model = (config.fast_model or config.default_model) if config else None
        if model is None:
            return None
        request = ClaudeRequest(
            system=[{"type": "text", "text": _prompt()}],
            messages=[{"role": "user", "content": f"<transcript>\n{words[:MAX_SUMMARY_INPUT]}\n</transcript>"}],
        )
        try:
            return await self._llm.structured(
                request, model=model, max_tokens=MAX_SUMMARY_TOKENS, output_format=TranscriptSummary
            )
        except LLMUnavailable as err:
            logger.warning("a transcript is saved without a summary (%s)", type(err).__name__)
            return None

    def _write(self, began: datetime, words: str, summary: TranscriptSummary | None) -> str:
        title = _flat(summary.title) if summary else "Transcript"
        parts = [f"# {title}", f"{began:%Y-%m-%d %H:%M}", summary.summary.strip() if summary else SUMMARY_FAILED]
        if summary and summary.actions:
            parts.append("## To do\n\n" + "\n".join(f"- {_flat(a)}" for a in summary.actions))
        parts.append(f"## Transcript\n\n{words}\n")
        self._dir.mkdir(parents=True, exist_ok=True)
        stem = f"{began:%Y-%m-%d %H.%M} {_file_title(title)}"
        name, n = f"{stem}.md", 2
        while (self._dir / name).exists():
            name, n = f"{stem} ({n}).md", n + 1
        (self._dir / name).write_text("\n\n".join(parts), encoding="utf-8")
        return name

    def _files(self) -> dict[str, Path]:
        return {p.name: p for p in self._dir.glob("*.md") if p.is_file()} if self._dir.is_dir() else {}

    def files(self) -> list[TranscriptFile]:
        """Newest first."""
        found = [
            TranscriptFile(name, datetime.fromtimestamp(path.stat().st_mtime, ZoneInfo("UTC")))
            for name, path in self._files().items()
        ]
        return sorted(found, key=lambda f: f.saved_at, reverse=True)

    def read(self, name: str) -> str | None:
        """Only a name from the folder's own listing counts, so a path can't lead anywhere else."""
        path = self._files().get(name)
        return path.read_text(encoding="utf-8") if path else None


def transcript_tools(book: Transcripts) -> list[ToolSpec]:
    async def start(args: dict[str, Any], ctx: ToolContext) -> str:
        await book.start(ctx.now)
        return "The transcript is running. If anyone else is in the room, remind him to tell them."

    async def stop(args: dict[str, Any], ctx: ToolContext) -> str:
        saved = await book.stop()
        if saved.name is None:
            return "Stopped. Nobody said anything, so there's no file."
        return f"Saved as {saved.name}.\n{saved.summary or 'It has no summary.'}"

    nothing: dict[str, Any] = {"type": "object", "properties": {}}
    return [
        ToolSpec(
            name="transcript_start",
            group=GROUP,
            description="Start writing down everything said in the room and played on the PC (a call, a video), "
            "only when Zach asks for a transcript.",
            input_schema=nothing,
            handler=start,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Starting the transcript",
        ),
        ToolSpec(
            name="transcript_stop",
            group=GROUP,
            description="Stop the running transcript and save it with a summary. Tell him in a sentence what it was.",
            input_schema=nothing,
            handler=stop,
            writes=True,
            act_then_tell=True,
            outside=True,
            activity="Writing up the transcript",
            timeout_s=90,
        ),
    ]
