"""Loads THEA's prompt layers from the database.

Prompts live in thea.prompts so her voice can be tuned without a deploy:
- core persona: the active prompt named `core`, else the versioned fallback in prompts/core.md
- situational: every other active prompt with context 'global', plus any contexts the turn asks
  for (e.g. 'morning_brief'), in id order so the prefix stays byte-stable
- preferences: what Zach asked for once and wants from then on (runtime/preferences.py), last, so a
  new one leaves what's cached before it alone
- stable profile: identity.* rendered by profile_context_repo
"""

from collections.abc import Sequence
from importlib.resources import files

from sqlalchemy.orm import Session

from thea_agent.runtime.context_builder import PromptLayers
from thea_agent.runtime.preferences import as_prompt
from thea_db.repositories import profile_context_repo, prompts_repo

CORE_PROMPT_NAME = "core"
GLOBAL_CONTEXT = "global"


def load_core_fallback() -> str:
    return files("thea_agent.runtime").joinpath("prompts", "core.md").read_text(encoding="utf-8").strip()


def load_layers(session: Session, contexts: Sequence[str] = ()) -> PromptLayers:
    wanted = {GLOBAL_CONTEXT, *contexts}
    core_row = prompts_repo.active_prompt(session, CORE_PROMPT_NAME)
    situational = [
        p.prompt for p in prompts_repo.active_prompts(session) if p.context in wanted and p.name != CORE_PROMPT_NAME
    ]
    asked_for = as_prompt(prompts_repo.preferences(session))
    return PromptLayers(
        core=core_row.prompt.strip() if core_row else load_core_fallback(),
        profile_block=profile_context_repo.get_profile_block(session),
        situational=[*situational, *asked_for],
    )
