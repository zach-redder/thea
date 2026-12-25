"""Google Drive: find files, read Docs, Sheets, Slides and text files, create new Docs and Sheets with approval.

She can read everything in Drive but can only change files she made (the drive.file permission).
"""

from __future__ import annotations

import json
import re
import secrets
from typing import Any

import httpx

from thea_agent.integrations.google import GoogleApi
from thea_agent.integrations.google_calendar import Tokens
from thea_agent.integrations.oauth import DRIVE
from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec

API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
GROUP = "drive_manage"
RESULTS = 15
MAX_BYTES = 2_000_000
_ID = re.compile(r"[\w-]{5,200}")

_G = "application/vnd.google-apps."
KINDS = {
    f"{_G}document": ("Google Doc", "text/plain"),
    f"{_G}spreadsheet": ("Google Sheet", "text/csv"),
    f"{_G}presentation": ("Google Slides", "text/plain"),
}
CREATE = {
    "doc": ("Google Doc", f"{_G}document", "text/markdown"),
    "sheet": ("Google Sheet", f"{_G}spreadsheet", "text/csv"),
}


def _kind(mime: str) -> str:
    return KINDS[mime][0] if mime in KINDS else ("folder" if mime == f"{_G}folder" else mime)


def drive_tools(tokens: Tokens, http: httpx.AsyncClient) -> list[ToolSpec]:
    api = GoogleApi(DRIVE, "Google Drive", tokens, http)

    async def search(args: dict[str, Any], ctx: ToolContext) -> str:
        words = str(args["query"]).replace("\\", "\\\\").replace("'", "\\'")
        params = {
            "q": f"fullText contains '{words}' and trashed = false",  # matches names too; best match first
            "pageSize": RESULTS,
            "fields": "files(id,name,mimeType,modifiedTime)",
        }
        files = (await api.send("GET", API, params=params)).get("files") or []
        lines = [
            f"- {f['name']} ({_kind(f['mimeType'])}, edited {str(f.get('modifiedTime'))[:10]}), id {f['id']}"
            for f in files
        ]
        return "\n".join(lines) or "No matching files."

    async def read(args: dict[str, Any], ctx: ToolContext) -> str:
        file_id = str(args["file_id"])
        if not _ID.fullmatch(file_id):  # it becomes part of a URL path
            raise ToolFailure("That isn't a Drive file id; search for the file first.")
        url = f"{API}/{file_id}"
        meta = await api.send("GET", url, params={"fields": "name,mimeType,size"})
        mime = str(meta.get("mimeType"))
        if mime in KINDS:
            text = await api.text(f"{url}/export", params={"mimeType": KINDS[mime][1]})
        elif mime.startswith("text/") or mime == "application/json":
            if int(meta.get("size") or 0) > MAX_BYTES:
                return f"{meta.get('name')} is too big to read."
            text = await api.text(url, params={"alt": "media"})
        else:
            return f"{meta.get('name')} ({mime}) can't be read as text."
        note = " Only the first sheet is shown." if mime == f"{_G}spreadsheet" else ""
        return f"{meta.get('name')} ({_kind(mime)}).{note}\n\n{text or '(empty)'}"

    async def create(args: dict[str, Any], ctx: ToolContext) -> str:
        label, target, source = CREATE[str(args["kind"])]
        boundary = secrets.token_hex(16)
        meta = json.dumps({"name": args["name"], "mimeType": target})
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: {source}; charset=UTF-8\r\n\r\n{args['content']}\r\n--{boundary}--"
        )
        made = await api.send(
            "POST",
            UPLOAD,
            params={"uploadType": "multipart", "fields": "webViewLink"},
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            content=body.encode(),
        )
        return f"{label} created: {made.get('webViewLink', '')}"

    def text(limit: int, about: str) -> dict[str, Any]:
        return {"type": "string", "minLength": 1, "maxLength": limit, "description": about}

    return [
        ToolSpec(
            name="drive_search",
            outside=True,
            group=GROUP,
            description="Find files in Zach's Google Drive by name or content. Returns ids for drive_read.",
            input_schema={
                "type": "object",
                "properties": {"query": text(200, "Words from the name or the text")},
                "required": ["query"],
            },
            handler=search,
            activity="Searching your Drive",
            needs_connection=True,
        ),
        ToolSpec(
            name="drive_read",
            outside=True,
            group=GROUP,
            description="Read a Google Doc, Sheet, Slides or text file from Zach's Drive. Not PDFs or Office files.",
            input_schema={
                "type": "object",
                "properties": {"file_id": text(200, "From drive_search")},
                "required": ["file_id"],
            },
            handler=read,
            activity="Reading a file",
            needs_connection=True,
        ),
        ToolSpec(
            name="drive_create_file",
            group=GROUP,
            description="Create a new Google Doc or Sheet in Zach's Drive, then tell him its name.",
            input_schema={
                "type": "object",
                "properties": {
                    "name": text(200, "File name"),
                    "kind": {"type": "string", "enum": list(CREATE)},
                    "content": text(50_000, "Markdown for a doc, CSV for a sheet"),
                },
                "required": ["name", "kind", "content"],
            },
            handler=create,
            writes=True,
            act_then_tell=True,
            wary=True,
            activity="Creating a file",
            summarize=lambda a: f'Create the {CREATE[a["kind"]][0]} "{a["name"]}"',
            needs_connection=True,
        ),
    ]
