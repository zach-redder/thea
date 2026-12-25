"""Her access to Zach's own records (thea_db.repositories.record_repo): look things up, keep them current."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.db import transaction
from thea_db.repositories import config_repo, record_repo
from thea_db.repositories.record_repo import BadRecord, Record

GROUP = "personal_records"
MAX_FOUND = 30
MAX_LINE = 400
PRIVATE = "Private mode is on, so nothing is written down."


def _line(record: Record) -> str:
    fields = json.dumps(record.fields, ensure_ascii=False, default=str)
    return f"{record.kind} #{record.id} {fields[:MAX_LINE]}"


def record_tools(factory: sessionmaker[Session]) -> list[ToolSpec]:
    async def search(args: dict[str, Any], ctx: ToolContext) -> str:
        def run() -> list[Record]:
            with transaction(factory) as session:
                return record_repo.search(session, kind=args.get("kind"), query=args.get("query"), limit=MAX_FOUND + 1)

        try:
            found = await asyncio.to_thread(run)
        except BadRecord as err:
            raise ToolFailure(str(err)) from err
        lines = [_line(r) for r in found[:MAX_FOUND]]
        if len(found) > MAX_FOUND:
            lines.append("There are more. Search with more words.")
        return "\n".join(lines) or "Nothing recorded about that."

    async def save(args: dict[str, Any], ctx: ToolContext) -> str:
        def run() -> int:
            with transaction(factory) as session:
                config = config_repo.get_config(session)
                if config is not None and config.privacy_mode:
                    raise ToolFailure(PRIVATE)
                return record_repo.save(session, args["kind"], args.get("id"), args["fields"])

        try:
            saved = await asyncio.to_thread(run)
        except BadRecord as err:
            raise ToolFailure(str(err)) from err
        return f"Saved: {args['kind']} #{saved}."

    kind = {"type": "string", "enum": list(record_repo.KINDS)}
    return [
        ToolSpec(
            name="records_search",
            outside=False,
            group=GROUP,
            description=(
                "Look things up in Zach's own records: people, interests, goals, projects, belongings (LEGO, "
                "books...), wardrobe, devices, vehicles, places, documents and where they're kept, food and supplies, "
                "skills, routines, and who he is (profile, personality, style, situation)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "kind": kind,
                    "query": {"type": "string", "maxLength": 100, "description": "One or two words to look for."},
                },
            },
            handler=search,
            activity="Looking through your records",
        ),
        ToolSpec(
            name="record_save",
            group=GROUP,
            description=(
                "Add a record, or change one (`id` from records_search; only the fields given change). The name "
                "fields are goal, project_name, skill_name, interest_name, routine_name, item_name; model "
                "for vehicles; name for the rest. Of profile, personality, style and situation there's one: no id. "
                "Goals: type is weekly, monthly, yearly or life. Tell him what you saved."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "kind": kind,
                    "id": {"type": "integer", "minimum": 1, "description": "Leave out to add a new one."},
                    "fields": {"type": "object", "description": "Field name to value. Dates: YYYY-MM-DD."},
                },
                "required": ["kind", "fields"],
            },
            handler=save,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Updating your records",
        ),
    ]
