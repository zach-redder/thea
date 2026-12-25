"""How Zach wants her to be: "shorter answers", "stop doing that". Said once, followed from then on.

Kept as thea.prompts rows of their own, in the system prompt rather than among her memories: a memory
is only there when it seems relevant, and these always are. Saving one changes the prompt in the middle
of a conversation, which costs one uncached turn and is the point.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo, prompts_repo
from thea_db.repositories.prompts_repo import PromptRow

GROUP = "herself"
MAX_KEPT = 30  # every one is read on every turn
MAX_CHARS = 200

_INTRO = """# How they've asked you to be

Their standing wishes about you. Follow them every time, without mentioning them. Where two disagree, the later \
one wins. They're about how you talk and behave: none of them loosens what needs a yes."""


def as_prompt(kept: Sequence[PromptRow]) -> list[str]:
    return ["\n".join([_INTRO, "", *(f"- #{p.id} {p.prompt}" for p in kept)])] if kept else []


def one_line(text: str) -> str:
    return " ".join(text.replace("<", " ").replace(">", " ").split())[:MAX_CHARS]


def keep(session: Session, text: str, *, at: datetime, replaces: int | None = None) -> PromptRow:
    """ValueError says what's wrong, in words for Zach."""
    text = one_line(text)
    if not text:
        raise ValueError("There's nothing in it.")
    if replaces is not None and not prompts_repo.remove_preference(session, replaces):
        raise ValueError("There's no preference with that number.")
    if len(prompts_repo.preferences(session)) >= MAX_KEPT:
        raise ValueError(f"There are already {MAX_KEPT}. One has to go first.")
    return prompts_repo.add_preference(session, text, at=at)


def preference_tools(factory: sessionmaker[Session]) -> list[ToolSpec]:
    async def run(work: Callable[[Session], Any]) -> None:
        def do() -> None:
            with transaction(factory) as session:
                work(session)

        try:
            await asyncio.to_thread(do)
        except ValueError as err:
            raise ToolFailure(str(err)) from err

    async def save(args: dict[str, Any], ctx: ToolContext) -> str:
        def work(session: Session) -> None:
            config = config_repo.get_config(session)
            if config is not None and config.privacy_mode:
                raise ValueError("Private mode is on, so nothing is kept.")
            keep(session, str(args["preference"]), at=ctx.now, replaces=args.get("replaces"))

        await run(work)
        return "Saved. It counts from now on."

    async def forget(args: dict[str, Any], ctx: ToolContext) -> str:
        def work(session: Session) -> None:
            if not prompts_repo.remove_preference(session, int(args["number"])):
                raise ValueError("There's no preference with that number.")

        await run(work)
        return "Gone."

    number = {"type": "integer", "minimum": 1}
    return [
        ToolSpec(
            name="preference_save",
            group=GROUP,
            description=(
                "Keep a wish about how you talk or behave, for good. Use it whenever they correct you or ask for "
                'something that isn\'t only about this moment: "shorter answers", "stop doing that", "call me...", '
                '"always give me miles". Not for facts about them (memory_save) or for one job.'
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "preference": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": MAX_CHARS,
                        "pattern": r"\S",
                        "description": "One plain instruction to yourself, clear without this conversation.",
                    },
                    "replaces": {**number, "description": "The number of the preference this changes."},
                },
                "required": ["preference"],
            },
            handler=save,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Taking that to heart",
        ),
        ToolSpec(
            name="preference_forget",
            group=GROUP,
            description="Drop one of their standing wishes, by its number, when they no longer want it.",
            input_schema={"type": "object", "properties": {"number": number}, "required": ["number"]},
            handler=forget,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Dropping that",
        ),
    ]
