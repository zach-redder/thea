"""Request/response models for the public API. JSON is snake_case and timestamps are UTC."""

import base64
import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from thea_agent.channels.base import ChannelKind
from thea_agent.channels.live import JobView
from thea_agent.channels.push import is_push_service
from thea_agent.integrations.oauth import Revocation
from thea_contracts import Delivery


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str


class DependencyStatus(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class DetailedHealthResponse(HealthResponse):
    dependencies: list[DependencyStatus]


MAX_MESSAGE_CHARS = 8000


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    # None = continue the current conversation (any device, within the continuity window) or start one.
    session_id: int | None = None
    channel: ChannelKind = ChannelKind.WEB
    room: str | None = None
    speak: bool = False  # streams only: also send the reply as audio, a sentence at a time


class ChatResponse(BaseModel):
    session_id: int
    reply: str
    created_at: datetime
    # True when the reply is THEA's plain fallback (model unreachable, refusal), not a real answer.
    degraded: bool = False


# Streamed turn events: SSE (`event: <type>`) and WebSocket frames carry the same payloads.
class StreamSession(BaseModel):
    type: Literal["session"] = "session"
    session_id: int


class StreamDelta(BaseModel):
    type: Literal["delta"] = "delta"
    text: str


class StreamDone(BaseModel):
    type: Literal["done"] = "done"
    session_id: int
    reply: str
    created_at: datetime


class StreamError(BaseModel):
    type: Literal["error"] = "error"
    session_id: int | None = None
    reply: str | None = None  # what THEA says instead, when there is a session
    detail: str


class StreamTool(BaseModel):
    """A tool started or finished. `label` is what to show while it runs ("Checking the weather")."""

    type: Literal["tool"] = "tool"
    session_id: int
    call_id: str
    name: str
    status: Literal["running", "done", "error", "denied", "timeout", "stopped", "unavailable"]
    label: str | None = None


class PendingApprovalOut(BaseModel):
    approval_id: str
    session_id: int
    tool: str
    summary: str
    arguments: dict[str, Any]
    expires_at: datetime


class StreamApproval(PendingApprovalOut):
    """THEA wants to do something outward-facing and is waiting for a yes (POST /approvals/resolve)."""

    type: Literal["approval"] = "approval"


class StreamAudio(BaseModel):
    """The next piece of her voice: base64 of raw 16-bit little-endian mono samples. Play them in order."""

    type: Literal["audio"] = "audio"
    data: str
    sample_rate: int


class StreamSaying(BaseModel):
    """She begins this sentence in so many milliseconds, so a screen can light up what it's about. With `audio`
    events it comes just before the first of that sentence."""

    type: Literal["saying"] = "saying"
    text: str
    in_ms: int = 0


class StreamTone(BaseModel):
    """How the next sentence is said. For her voice; `speak_along` takes it out."""

    type: Literal["tone"] = "tone"
    delivery: Delivery


class StreamSpeechFailed(BaseModel):
    """She couldn't say the rest out loud. The written reply isn't affected."""

    type: Literal["speech_failed"] = "speech_failed"
    detail: str


class LiveRoom(BaseModel):
    """What a room is doing now. The last state stands until the next one."""

    type: Literal["room"] = "room"
    room: str
    state: Literal["idle", "listening", "hearing", "speaking"]


class LiveHeard(BaseModel):
    """Someone asked something in a room. The turn's own events follow, the same as in /chat/stream."""

    type: Literal["heard"] = "heard"
    room: str
    text: str


StreamEvent = (
    StreamSession
    | StreamDelta
    | StreamDone
    | StreamError
    | StreamTool
    | StreamApproval
    | StreamAudio
    | StreamSaying
    | StreamTone
    | StreamSpeechFailed
)


class TranscribeResponse(BaseModel):
    text: str
    addressed: float  # how much it sounds like it was said to her, 0 to 1


class HomeDevice(BaseModel):
    id: str
    name: str
    kind: str  # Home Assistant's domain: light, switch, lock...
    state: str
    on: bool
    reachable: bool
    asks: bool  # changing it needs a second yes
    actions: list[str]
    sensor: str | None = None  # what a sensor measures: temperature, motion...
    unit: str | None = None
    brightness_percent: int | None = None
    temperature: float | None = None
    target_temperature: float | None = None


class HomeRoom(BaseModel):
    name: str
    devices: list[HomeDevice]


class HomeScene(BaseModel):
    id: str
    name: str
    asks: bool


class HomeResponse(BaseModel):
    configured: bool
    problem: str | None = None  # why there's nothing to show, safe to show itself
    you_are_in: str | None = None
    rooms: list[HomeRoom] = Field(default_factory=list)
    scenes: list[HomeScene] = Field(default_factory=list)


class HomeAct(BaseModel):
    device: str = Field(max_length=100)
    action: str = Field(max_length=40)
    brightness_percent: int | None = Field(default=None, ge=1, le=100)
    temperature: float | None = Field(default=None, ge=5, le=95)
    confirmed: bool = False


class MachineDisk(BaseModel):
    name: str
    free: float  # GB, like the memory
    size: float


class MachineResponse(BaseModel):
    cpu: float  # percent
    memory_used: float
    memory: float
    disks: list[MachineDisk]


class ListeningSwitch(BaseModel):
    on: bool


class RoomListening(BaseModel):
    on: bool  # the switch
    room: str | None  # None when no computer is set up as a room
    listening: bool  # a microphone is open right now
    problem: str | None = None
    needs_name: Literal["setting", "call", "voice"] | None = None  # why most sentences need her name first
    call: str | None = None  # the program that has the microphone


class SessionSummary(BaseModel):
    id: int
    channel: str
    started_at: datetime
    last_active_at: datetime | None
    ended_at: datetime | None
    message_count: int
    preview: str | None


class SessionListResponse(BaseModel):
    items: list[SessionSummary]
    total: int
    offset: int
    limit: int
    has_more: bool


class SessionMessage(BaseModel):
    id: int
    role: str
    content: str
    channel: str | None
    created_at: datetime


class SessionToolCall(BaseModel):
    id: int
    tool: str
    arguments: dict[str, Any]
    status: str | None
    approved_by: str | None
    output: str | None
    created_at: datetime | None


class SessionDetail(BaseModel):
    id: int
    channel: str
    started_at: datetime
    last_active_at: datetime | None
    ended_at: datetime | None
    summary: str | None
    messages: list[SessionMessage]
    tool_calls: list[SessionToolCall] = Field(default_factory=list)


class ListRequest(BaseModel):
    search: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class ApprovalDecision(BaseModel):
    approval_id: str = Field(max_length=64)
    approved: bool


class SpokenAnswer(BaseModel):
    text: str = Field(max_length=MAX_MESSAGE_CHARS)


class AnswerSettled(BaseModel):
    """`answer`: what the words did to the question that was waiting. None: they weren't an answer."""

    answer: str | None
    say: str | None = None  # why it isn't settled yet


class AskSwitch(BaseModel):
    """Relaxed: she only asks about what can't be undone or reaches other people (ADR 0025)."""

    relaxed: bool


class ApprovalResolved(BaseModel):
    approval_id: str
    decision: str  # what counts: yours, or the timeout/stop that got there first


class PendingApprovals(BaseModel):
    items: list[PendingApprovalOut]


class StopResponse(BaseModel):
    stopped: bool
    approvals_cancelled: int


class ShareRequest(BaseModel):
    """Something the phone's share sheet sends to THEA ("remember this")."""

    kind: Literal["link", "note", "text"]
    content: str = Field(min_length=1, max_length=400)
    title: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _links_are_web_links(self) -> "ShareRequest":
        if self.kind == "link" and not re.match(r"https?://\S+$", self.content.strip()):
            raise ValueError("a link has to start with http:// or https://")
        return self


class ShareResponse(BaseModel):
    remembered: bool


class PhoneContextResponse(BaseModel):
    kept: bool  # false while privacy mode is on


class MetricSample(BaseModel):
    area: str = Field(max_length=40)
    name: str = Field(max_length=40)
    value: float = Field(allow_inf_nan=False)
    day: date | None = None  # local day; default today. A night's sleep belongs to the day he woke up


class MetricLogRequest(BaseModel):
    samples: list[MetricSample] = Field(min_length=1, max_length=400)


class MetricLogResponse(BaseModel):
    saved: int


class StatPoint(BaseModel):
    day: date
    value: float | None  # null = no data for that day


class StatSeries(BaseModel):
    area: str
    name: str
    label: str
    unit: str | None
    how: Literal["average", "total", "latest"]  # what `value` is over the range
    value: float
    previous: float | None  # the same for the period before
    points: list[StatPoint]  # oldest first, ending today


class StatsSummaryResponse(BaseModel):
    range_days: int
    items: list[StatSeries]


class StatsSeriesResponse(BaseModel):
    area: str
    range_days: int
    series: list[StatSeries]


class LifeMoment(BaseModel):
    kind: str  # task, focus, habit, talk, memory (a life event), phone, or the account it came from
    text: str
    at: datetime | None  # null = only the day is known
    minutes: int | None  # of a focus session
    conversation_id: int | None


class LifeNumber(BaseModel):
    name: str
    label: str
    unit: str | None
    value: float


class LifeDay(BaseModel):
    day: date
    moments: list[LifeMoment]  # in the order they happened; those without a time last
    numbers: list[LifeNumber]


class LifeListResponse(BaseModel):
    items: list[LifeDay]  # newest first; offset, limit and total count days
    total: int
    offset: int
    limit: int
    has_more: bool


class HabitLogRequest(BaseModel):
    habit_id: int
    status: Literal["done", "skipped", "missed", "clear"] = "done"  # clear = undo
    day: date | None = None  # local day; default today, up to a week back
    notes: str | None = Field(default=None, max_length=500)


class HabitCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    frequency: str = Field(max_length=60)
    category: str | None = Field(default=None, max_length=60)


class HabitDay(BaseModel):
    day: date
    status: str | None
    due: bool


class HabitItem(BaseModel):
    id: int
    name: str
    category: str | None
    frequency: str | None
    due: bool  # one of its days, whether or not it's done yet
    today: str | None
    streak: int
    best: int
    streak_unit: Literal["day", "week"]
    done_30: int
    recent: list[HabitDay]  # the last two weeks, oldest first


class HabitListResponse(BaseModel):
    items: list[HabitItem]
    total: int
    offset: int
    limit: int
    has_more: bool


class HabitArchiveResponse(BaseModel):
    archived: bool


class AgendaEntry(BaseModel):
    title: str
    start: datetime | date  # a plain date for all-day events
    end: datetime | date
    all_day: bool
    location: str | None


class AgendaResponse(BaseModel):
    state: Literal["ok", "not_connected", "unavailable"]
    items: list[AgendaEntry]


class ProjectTile(BaseModel):
    platform: str
    name: str
    state: str
    health: Literal["ok", "problem", "idle"]
    checked_at: datetime


class ProjectsResponse(BaseModel):
    items: list[ProjectTile]


class ReminderItem(BaseModel):
    id: int
    text: str
    due_at: datetime


class ReminderDone(BaseModel):
    done: bool


TaskState = Literal["open", "done", "removed"]


class TaskItem(BaseModel):
    id: int
    title: str
    notes: str | None
    project: str | None
    due_on: date | None
    repeats: str | None
    important: bool
    minutes: int | None
    state: TaskState
    pressing: bool  # for today: due, overdue, or one of its days
    late: bool
    source: str
    source_url: str | None


class TaskListRequest(BaseModel):
    search: str | None = Field(default=None, max_length=200)


class TaskListResponse(BaseModel):
    """Everything open at once: it's one person's list, and it has a limit."""

    today: date
    items: list[TaskItem]
    resting: list[TaskItem]  # daily ones that aren't for today
    done: list[TaskItem]  # today


class TaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200, pattern=r"\S")
    notes: str | None = Field(default=None, max_length=1000)
    project: str | None = Field(default=None, max_length=100)
    due_on: date | None = None
    repeats: str | None = Field(default=None, max_length=60)
    important: bool = False
    minutes: int | None = Field(default=None, ge=1, le=1440)


class TaskUpdateRequest(BaseModel):
    """Only what's sent changes; null clears it."""

    id: int
    title: str = Field(default="", max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    project: str | None = Field(default=None, max_length=100)
    due_on: date | None = None
    repeats: str | None = Field(default=None, max_length=60)
    important: bool = False
    minutes: int | None = Field(default=None, ge=1, le=1440)


class TaskSettleRequest(BaseModel):
    id: int
    state: TaskState


class KeptOutItem(BaseModel):
    title: str
    why: str  # in a few words; empty when it's plain
    at: datetime


class FocusSession(BaseModel):
    tasks: list[TaskItem]  # still to do
    started_at: datetime
    until: datetime | None
    kept_out: list[KeptOutItem]  # the newest first
    hardcore: bool
    locked: bool  # it can't be ended now
    free_for: str | None  # the appointment that opened it


class FocusResponse(BaseModel):
    session: FocusSession | None
    browser: bool  # whether an extension is there to put tabs away


class FocusStartRequest(BaseModel):
    task_ids: list[int] = Field(min_length=1, max_length=5)
    minutes: int | None = Field(default=None, ge=5, le=240)
    hardcore: bool = False


class FocusAllowRequest(BaseModel):
    whole_site: bool = False


class TodayResponse(BaseModel):
    date: date
    timezone: str
    agenda: AgendaResponse
    habits: list[HabitItem]  # due today, or already logged today
    news: list[str]
    reminders: list[ReminderItem]  # due today or overdue, until ticked off
    tasks: list[TaskItem]  # still to do today, the most pressing first


MemoryStatus = Literal["active", "superseded", "forgotten"]


class MemoryListRequest(BaseModel):
    search: str | None = Field(default=None, max_length=200)
    status: MemoryStatus | None = None
    order: Literal["newest", "weight"] = "newest"  # weight: what matters most first
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class MemoryItem(BaseModel):
    id: int
    content: str
    occurred_at: datetime | None
    created_at: datetime | None
    last_recalled_at: datetime | None
    salience: int | None
    status: str
    superseded_by: int | None
    source: str | None
    conversation_id: int | None = Field(description="The conversation it came from, for 'why do you remember this?'")
    related_table: str | None
    related_id: int | None
    related_name: str | None


class MemoryListResponse(BaseModel):
    items: list[MemoryItem]
    total: int
    offset: int
    limit: int
    has_more: bool


class DeleteResponse(BaseModel):
    deleted: bool


class SessionEndRequest(BaseModel):
    session_id: int | None = Field(default=None, description="Defaults to the current conversation")


class SessionEndResponse(BaseModel):
    session_id: int
    ended: bool
    summary: str | None
    remembered: int = Field(description="Memories added, merged or corrected")


class IntegrationOut(BaseModel):
    name: str
    enabled: bool
    status: str = Field(description="connected, not_configured or expired (sign in again)")
    can_connect: bool = Field(description="A sign-in can be started from the web app right now")


class IntegrationList(BaseModel):
    items: list[IntegrationOut]


class ConnectStarted(BaseModel):
    authorize_url: str


class AccountRequest(BaseModel):
    name: str = Field(min_length=1, max_length=50, description="A thea.integrations name")


class FinishSignInRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=50, description="google, microsoft, spotify, twitch or plaid")
    state: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=2000, description="Plaid doesn't send one")


class DisconnectResponse(BaseModel):
    disconnected: bool
    revocation: Revocation = Field(
        description="revoked; unconfirmed or unsupported (remove THEA in the account's own settings too); "
        "kept (another connected account shares the permission)"
    )


def _key_bytes(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)

    @field_validator("p256dh")
    @classmethod
    def _point(cls, value: str) -> str:
        raw = _key_bytes(value)
        if len(raw) != 65 or raw[0] != 4:
            raise ValueError("not a device key")
        return value

    @field_validator("auth")
    @classmethod
    def _secret(cls, value: str) -> str:
        if len(_key_bytes(value)) != 16:
            raise ValueError("not a device secret")
        return value


class PushSubscribeRequest(BaseModel):
    endpoint: str = Field(max_length=2000)
    keys: PushKeys
    device: str | None = Field(default=None, max_length=60)

    @field_validator("endpoint")
    @classmethod
    def _known_service(cls, value: str) -> str:
        if not is_push_service(value):
            raise ValueError("not a browser push service")
        return value


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(max_length=2000)


class PushKey(BaseModel):
    public_key: str | None


class PushDone(BaseModel):
    done: bool


class PushSent(BaseModel):
    sent: int  # devices that took it


class MemoryDraft(BaseModel):
    content: str = Field(min_length=1, max_length=400, pattern=r"\S")
    salience: int | None = Field(default=None, ge=1, le=5)


class ModeSwitch(BaseModel):
    mode: Literal["active", "private", "asleep", "off"]


class ModeState(BaseModel):
    mode: Literal["active", "private", "asleep", "off"]
    since: datetime | None  # None: she has never been switched
    recording: bool = False  # a transcript is running


class BriefTime(BaseModel):
    """When the morning brief comes, on his clock ("07:30"); null for none."""

    at: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class RemarkSwitch(BaseModel):
    """Whether she may say something unasked about what he's doing on the PC."""

    on: bool


class ProtocolItem(BaseModel):
    name: str
    steps: list[str]  # in words
    mood: str
    quiet: bool


class ProtocolList(BaseModel):
    active: str | None
    items: list[ProtocolItem]


class ProtocolRun(BaseModel):
    name: str | None = Field(default=None, max_length=80)  # None: back to normal


class ProtocolSaid(BaseModel):
    said: str


class JobList(BaseModel):
    items: list[JobView]  # oldest first


class WorkshopOpen(BaseModel):
    topic: str | None = Field(default=None, max_length=120)  # None: what there is to choose from


class WorkshopLaunch(BaseModel):
    opens: str = Field(max_length=64)


class LearnedRemark(BaseModel):
    kind: str
    answered: int
    ignored: int
    willing: float  # how often she still says something like it, 0 to 1


class LearnedState(BaseModel):
    """What she makes of how he takes it when she speaks up. Counts only."""

    remarks: list[LearnedRemark]
    wrong: int  # she answered something that wasn't for her
    missed: int  # she let something pass that was
    jokes: list[str]  # running ones that landed


class EyesSwitch(BaseModel):
    on: bool


class SeenItem(BaseModel):
    at: datetime
    text: str


class EyesState(BaseModel):
    on: bool
    watching: bool  # off for private mode, sleep and hand control, even when switched on
    problem: str | None = None
    present: bool = False
    company: bool = False
    seen: list[SeenItem] = []


class AttentionSwitches(BaseModel):
    name_only: bool  # she only answers in a room when she hears her name
    bookends: bool  # a word in the morning, a wrap-up in the evening
    prepares: bool  # she opens what he needs, and leaves replies in his drafts
    offers: bool  # she offers the protocol that goes with what he's doing
    catch_up: bool  # when he's back: the lights, and what he missed
    routines: bool  # she asks for what he usually does about now
    looks: bool  # she sees what's in the window he's in, not just what it's called
    finds: bool = True  # she puts what he has to do on her list, from his accounts and pages


class RecordField(BaseModel):
    name: str
    type: str  # text, words, number, yes_no, date; "other" can't be filled in by hand


class RecordValue(BaseModel):
    name: str
    value: Any


class RecordItem(BaseModel):
    id: int
    values: list[RecordValue]


class RecordGroup(BaseModel):
    kind: str
    single: bool  # there's one of these, like the profile
    fields: list[RecordField]
    items: list[RecordItem]


class RecordGroups(BaseModel):
    groups: list[RecordGroup]


class SaveRecord(BaseModel):
    kind: str
    id: int | None = Field(default=None, ge=1)
    fields: dict[str, Any] = Field(min_length=1, max_length=40)


class SavedRecord(BaseModel):
    id: int


class DeleteRecord(BaseModel):
    kind: str
    id: int = Field(ge=1)


class NewPhrase(BaseModel):
    phrase: str = Field(min_length=1, max_length=80)
    request: str = Field(min_length=1, max_length=1000)
    on_button: bool = False


class PhraseItem(BaseModel):
    id: int
    phrase: str
    request: str
    on_button: bool  # the phone's Action button does this one


class NewPreference(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class PreferenceItem(BaseModel):
    id: int
    text: str


class PreferenceList(BaseModel):
    items: list[PreferenceItem]


class PhraseList(BaseModel):
    items: list[PhraseItem]


class PhoneAction(BaseModel):
    message: str | None = Field(default=None, max_length=MAX_MESSAGE_CHARS)  # None: the phrase on the button


class PhoneReply(BaseModel):
    reply: str  # written to be read out loud


class Timing(BaseModel):
    name: str
    ms: int


class TurnTiming(BaseModel):
    at: datetime
    channel: str
    stages: list[Timing]  # when each was reached, counted from the start of the turn
    tools: list[Timing]  # how long each took, waiting for approval included


class TimingList(BaseModel):
    items: list[TurnTiming]


class TranscriptItem(BaseModel):
    name: str
    saved_at: datetime


class TranscriptState(BaseModel):
    running: bool
    started_at: datetime | None
    items: list[TranscriptItem]


class SavedTranscript(BaseModel):
    name: str | None
    summary: str | None


class TranscriptText(BaseModel):
    name: str
    text: str
