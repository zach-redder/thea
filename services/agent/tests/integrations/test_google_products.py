"""Drive, Contacts and YouTube. Synthetic files and people."""

from connector_fakes import CTX, FakeService, Tokens, by_name

from thea_agent.integrations.contacts import contacts_tool
from thea_agent.integrations.drive import drive_tools
from thea_agent.integrations.youtube import youtube_tool

FILE = "1AbcDefGhiJkl"


def meta(kind: str, **extra: object) -> dict[str, object]:
    return {"id": FILE, "name": "Plan", "mimeType": kind, "modifiedTime": "2026-12-20T10:00:00Z", **extra}


async def test_drive_search_escapes_the_query() -> None:
    fake = FakeService({"GET /drive/v3/files": {"files": [meta("application/vnd.google-apps.document")]}})
    text = await by_name(drive_tools(Tokens(), fake.http))["drive_search"].handler({"query": "sam's \\ plan"}, CTX)
    q = fake.seen[0].url.params["q"]
    assert "fullText contains 'sam\\'s \\\\ plan'" in q and "trashed = false" in q
    assert "Plan (Google Doc" in text and FILE in text


async def test_drive_reads_docs_sheets_and_text_but_not_binaries() -> None:
    cases = {
        "application/vnd.google-apps.document": ("export", "text/plain"),
        "application/vnd.google-apps.spreadsheet": ("export", "text/csv"),
        "text/markdown": ("media", None),
    }
    for kind, (how, export_as) in cases.items():
        path = f"/drive/v3/files/{FILE}"
        fake = FakeService({f"GET {path}": meta(kind, size="5"), f"GET {path}/export": "exported words"})
        text = await by_name(drive_tools(Tokens(), fake.http))["drive_read"].handler({"file_id": FILE}, CTX)
        last = fake.seen[-1].url
        if how == "export":
            assert last.params["mimeType"] == export_as and "exported words" in text
        else:
            assert last.params["alt"] == "media"

    fake = FakeService({f"GET /drive/v3/files/{FILE}": meta("video/mp4")})
    text = await by_name(drive_tools(Tokens(), fake.http))["drive_read"].handler({"file_id": FILE}, CTX)
    assert "can't be read as text" in text and len(fake.seen) == 1


async def test_drive_creates_a_doc_after_approval() -> None:
    fake = FakeService({"POST /upload/drive/v3/files": {"webViewLink": "https://docs.google.com/x"}})
    create = by_name(drive_tools(Tokens(), fake.http))["drive_create_file"]
    args = {"name": "Trip", "kind": "doc", "content": "# Day 1"}
    assert create.requires_confirm(None) and create.summarize(args) == 'Create the Google Doc "Trip"'
    assert "docs.google.com" in await create.handler(args, CTX)
    body = fake.seen[0].content.decode()
    assert "application/vnd.google-apps.document" in body and "text/markdown" in body and "# Day 1" in body


async def test_contacts_warm_the_cache_once_and_retry_when_cold() -> None:
    person = {
        "names": [{"displayName": "Sam Lee"}],
        "phoneNumbers": [{"value": "+1 555 0100", "type": "mobile"}],
        "emailAddresses": [{"value": "sam@example.com"}],
    }
    fake = FakeService({"GET /v1/people:searchContacts": {"results": [{"person": person}]}})
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    tool = contacts_tool(Tokens(), fake.http, sleep=sleep)
    text = await tool.handler({"name": "sam"}, CTX)
    assert "Sam Lee" in text and "+1 555 0100 (mobile)" in text and "sam@example.com" in text
    await tool.handler({"name": "sam"}, CTX)
    assert [r.url.params["query"] for r in fake.seen] == ["", "sam", "sam"] and waits == []

    empty = FakeService({"GET /v1/people:searchContacts": {}})
    text = await contacts_tool(Tokens(), empty.http, sleep=sleep).handler({"name": "nobody"}, CTX)
    assert "No contact" in text and len(waits) == 1 and len(empty.seen) == 3


async def test_youtube_channel_and_latest_videos() -> None:
    channel = {
        "snippet": {"title": "My Channel"},
        "statistics": {"subscriberCount": "1200", "viewCount": "34000", "videoCount": "12"},
        "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}},
    }
    video = {
        "snippet": {"title": "Clip", "publishedAt": "2026-12-20T10:00:00Z"},
        "statistics": {"viewCount": "99", "likeCount": "8", "commentCount": "2"},
    }
    fake = FakeService(
        {
            "GET /youtube/v3/channels": {"items": [channel]},
            "GET /youtube/v3/playlistItems": {"items": [{"contentDetails": {"videoId": "v1"}}]},
            "GET /youtube/v3/videos": {"items": [video]},
        }
    )
    text = await youtube_tool(Tokens(), fake.http).handler({}, CTX)
    assert "My Channel: 1,200 subscribers" in text and "Clip (2026-12-20): 99 views, 8 likes, 2 comments" in text

    text = await youtube_tool(Tokens(), FakeService({"GET /youtube/v3/channels": {}}).http).handler({}, CTX)
    assert "no YouTube channel" in text
