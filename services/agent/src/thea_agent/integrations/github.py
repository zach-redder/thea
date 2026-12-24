"""GitHub: open PRs, review requests and CI state; commenting needs Zach's yes.

Auth is a fine-grained personal access token (GITHUB_TOKEN in .env, ADR 0008): static, no refresh.
One GraphQL query gives the whole picture; comments go through REST. Everything GitHub returns is
outside content (PR titles are written by anyone), so it reaches the model fenced as data.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.orm import Session, sessionmaker

from thea_agent.tools.registry import ToolContext, ToolFailure, ToolSpec
from thea_db.awareness_store import AwarenessStore
from thea_db.db import transaction
from thea_db.repositories import tool_repo

API = "https://api.github.com"
TIMEOUT_S = 10.0
GROUP = "github_manage"
SYNC_TTL_S = 45 * 60  # three missed 15-minute syncs and the news goes quiet
MAX_COMMENT_CHARS = 4000
_REPO = re.compile(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}")

_QUERY = """
query {
  viewer {
    login
    pullRequests(states: OPEN, first: 20, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes { ...pr }
    }
  }
  reviews: search(query: "is:pr is:open review-requested:@me archived:false", type: ISSUE, first: 10) {
    nodes { ... on PullRequest { ...pr } }
  }
}
fragment pr on PullRequest {
  number title url isDraft reviewDecision updatedAt
  repository { nameWithOwner }
  author { login }
  commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
}
"""

CI_WORDS = {"SUCCESS": "CI passing", "FAILURE": "CI failing", "ERROR": "CI erroring", "PENDING": "CI running"}
REVIEW_WORDS = {"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested", "REVIEW_REQUIRED": "awaiting review"}


@dataclass(frozen=True)
class PullRequest:
    repo: str
    number: int
    title: str
    author: str | None
    draft: bool
    ci: str | None
    review: str | None
    updated_at: datetime

    def status(self) -> str:
        """Structured fields only (GitHub restricts repo names and logins to safe characters); no title."""
        bits = [b for b in (CI_WORDS.get(self.ci or ""), REVIEW_WORDS.get(self.review or "")) if b]
        if self.draft:
            bits.insert(0, "draft")
        return f"{self.repo}#{self.number}" + (f" ({', '.join(bits)})" if bits else "")

    def line(self) -> str:
        bits = [b for b in (CI_WORDS.get(self.ci or ""), REVIEW_WORDS.get(self.review or "")) if b]
        if self.draft:
            bits.insert(0, "draft")
        status = f" ({', '.join(bits)})" if bits else ""
        return f'{self.repo}#{self.number} "{self.title}"{status}'


@dataclass(frozen=True)
class Overview:
    login: str
    mine: list[PullRequest]
    to_review: list[PullRequest]


def _pr(node: dict[str, Any]) -> PullRequest:
    commits = (node.get("commits") or {}).get("nodes") or []
    rollup = (commits[0].get("commit") or {}).get("statusCheckRollup") if commits else None
    return PullRequest(
        repo=node["repository"]["nameWithOwner"],
        number=int(node["number"]),
        title=str(node["title"]),
        author=(node.get("author") or {}).get("login"),
        draft=bool(node.get("isDraft")),
        ci=(rollup or {}).get("state"),
        review=node.get("reviewDecision"),
        updated_at=datetime.fromisoformat(str(node["updatedAt"]).replace("Z", "+00:00")),
    )


class GitHub:
    def __init__(self, token: str | None, http: httpx.AsyncClient) -> None:
        self._token = token
        self._http = http

    @property
    def configured(self) -> bool:
        return bool(self._token)

    def _headers(self) -> dict[str, str]:
        if not self._token:
            raise ToolFailure("GitHub isn't connected yet.")
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def _send(self, method: str, path: str, json: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http.request(
                method, f"{API}{path}", json=json, headers=self._headers(), timeout=TIMEOUT_S
            )
        except httpx.HTTPError as err:
            raise ToolFailure("GitHub didn't answer.") from err
        if response.status_code in (401, 403):
            raise ToolFailure("GitHub refused the token; it may have expired or lack access.")
        if response.status_code == 404:
            raise ToolFailure("GitHub couldn't find that (or the token can't see it).")
        if response.status_code >= 400:
            raise ToolFailure(f"GitHub said no ({response.status_code}).")
        data: dict[str, Any] = response.json()
        return data

    async def overview(self) -> Overview:
        data = await self._send("POST", "/graphql", {"query": _QUERY})
        if data.get("errors") and not data.get("data"):
            raise ToolFailure("GitHub couldn't answer that query.")
        viewer = data["data"]["viewer"]
        mine = [_pr(n) for n in viewer["pullRequests"]["nodes"] if n]
        to_review = [_pr(n) for n in data["data"]["reviews"]["nodes"] if n and n.get("number")]
        return Overview(viewer["login"], mine, to_review)

    async def comment(self, repo: str, number: int, body: str) -> str:
        if not _REPO.fullmatch(repo):  # it becomes part of a URL path: nothing but a real owner/name
            raise ToolFailure("The repository should look like owner/name.")
        created = await self._send("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})
        return str(created.get("html_url", ""))


def render_overview(o: Overview) -> str:
    lines = [f"GitHub account: {o.login}."]
    lines.append("Their open pull requests:" if o.mine else "They have no open pull requests.")
    lines += [f"- {p.line()}" for p in o.mine]
    if o.to_review:
        lines.append("Waiting on their review:")
        lines += [f"- {p.line()} by {p.author or 'someone'}" for p in o.to_review]
    return "\n".join(lines)


def awareness_lines(o: Overview) -> list[str]:
    """Only what's worth knowing unasked: broken CI, requested changes, approvals, review requests.

    These ride in the system prompt, so they carry no free text anyone else wrote (no PR titles);
    she gets titles from the github_pull_requests tool, whose output is fenced as untrusted.
    """
    lines = []
    for p in o.mine:
        if p.ci in ("FAILURE", "ERROR") or p.review in ("CHANGES_REQUESTED", "APPROVED"):
            lines.append(f"PR {p.status()}")
    lines += [f"Review requested: {p.status()} by {p.author or 'someone'}" for p in o.to_review[:3]]
    return lines


class GitHubSync:
    source = "github"
    group = GROUP

    def __init__(self, github: GitHub, awareness: AwarenessStore, session_factory: sessionmaker[Session]) -> None:
        self._github = github
        self._awareness = awareness
        self._factory = session_factory

    def _enabled(self) -> bool:
        with transaction(self._factory) as session:
            group = tool_repo.tool_groups(session).get(GROUP)
        return group is not None and group.enabled

    async def run(self, now: datetime) -> None:
        # Switched off (or no token): don't even call GitHub, and clear what she knew.
        if not self._github.configured or not await asyncio.to_thread(self._enabled):
            await self._awareness.clear(self.source)
            return
        overview = await self._github.overview()
        await self._awareness.publish("github", awareness_lines(overview), at=now, ttl_s=SYNC_TTL_S)


COMMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "repo": {"type": "string", "description": "owner/name"},
        "number": {"type": "integer", "minimum": 1, "description": "Issue or pull request number"},
        "body": {"type": "string", "minLength": 1, "maxLength": MAX_COMMENT_CHARS, "description": "Markdown"},
    },
    "required": ["repo", "number", "body"],
}


def github_tools(github: GitHub) -> list[ToolSpec]:
    async def prs(args: dict[str, Any], ctx: ToolContext) -> str:
        return render_overview(await github.overview())

    async def comment(args: dict[str, Any], ctx: ToolContext) -> str:
        url = await github.comment(str(args["repo"]), int(args["number"]), str(args["body"]))
        return f"Comment posted: {url}"

    return [
        ToolSpec(
            name="github_pull_requests",
            group=GROUP,
            description=(
                "Zach's open GitHub pull requests with CI and review state, plus PRs waiting on his review. "
                "Use for anything about his PRs, builds or reviews."
            ),
            input_schema={"type": "object", "properties": {}},
            handler=prs,
            activity="Checking GitHub",
            is_available=lambda: github.configured,
        ),
        ToolSpec(
            name="github_comment",
            group=GROUP,
            description=(
                "Post a comment on a GitHub issue or pull request as Zach. Only when he asks for it; "
                "he sees the exact text and approves it before it's posted."
            ),
            input_schema=COMMENT_SCHEMA,
            handler=comment,
            writes=True,
            activity="Posting to GitHub",
            summarize=lambda a: f"Comment on {a.get('repo')}#{a.get('number')}",
            is_available=lambda: github.configured,
        ),
    ]
