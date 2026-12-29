# Auto-generated from THEA DB.xlsx via app/schema_reader.py. Do not hand-edit; re-run generate_models.py.

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, Boolean, Column, Date, DateTime, Integer, Numeric, Text, Time
from sqlalchemy.dialects.postgresql import JSONB

from thea_db.models.base import Base


class Config(Base):
    __tablename__ = "config"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    name = Column(Text)
    version = Column(Text)
    voice = Column(Text)
    response_style = Column(Text)
    wake_word = Column(Text)
    is_listening = Column(Boolean)
    default_model = Column(Text)
    fast_model = Column(Text)
    max_context_tokens = Column(Integer)
    temperature = Column(Numeric)
    max_response_length = Column(Integer)
    location = Column(Text)
    timezone = Column(Text)
    units = Column(Text)
    privacy_mode = Column(Boolean)
    do_not_disturb = Column(Boolean)
    do_not_disturb_start = Column(Time)
    do_not_disturb_end = Column(Time)
    notes = Column(Text)
    updated_at = Column(DateTime(timezone=True))
    morning_brief_at = Column(Time)
    comments_unasked = Column(Boolean)


class Prompts(Base):
    __tablename__ = "prompts"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    context = Column(Text)
    prompt = Column(Text, nullable=False)
    active = Column(Boolean, nullable=False)
    notes = Column(Text)
    updated_at = Column(DateTime(timezone=True))


class Tools(Base):
    __tablename__ = "tools"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    description = Column(Text)
    integration_id = Column(Integer)
    schema = Column(JSONB)
    enabled = Column(Boolean)
    requires_confirm = Column(Boolean)
    notes = Column(Text)
    updated_at = Column(DateTime(timezone=True))


class Integrations(Base):
    __tablename__ = "integrations"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    name = Column(Text)
    enabled = Column(Boolean)
    api_endpoint = Column(Text)
    auth_type = Column(Text)
    scopes = Column(ARRAY(Text))
    last_synced = Column(DateTime(timezone=True))
    status = Column(Text)
    notes = Column(Text)
    updated_at = Column(DateTime(timezone=True))


class Memories(Base):
    __tablename__ = "memories"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1024))
    occurred_at = Column(DateTime(timezone=True))
    source = Column(Text)
    related_table = Column(Text)
    related_id = Column(Integer)
    salience = Column(Integer)
    status = Column(Text)
    superseded_by = Column(Integer)
    last_recalled_at = Column(DateTime(timezone=True))
    notes = Column(Text)
    created_at = Column(DateTime(timezone=True))


class Conversations(Base):
    __tablename__ = "conversations"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    channel = Column(Text, nullable=False)
    room = Column(Text)
    started_at = Column(DateTime(timezone=True), nullable=False)
    last_active_at = Column(DateTime(timezone=True))
    ended_at = Column(DateTime(timezone=True))
    summary = Column(Text)
    private = Column(Boolean)


class Messages(Base):
    __tablename__ = "messages"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, nullable=False)
    role = Column(Text, nullable=False)
    content = Column(Text, nullable=False)
    channel = Column(Text)
    model = Column(Text)
    tokens_in = Column(Integer)
    tokens_out = Column(Integer)
    cache_read_tokens = Column(Integer)
    cache_write_tokens = Column(Integer)
    latency_ms = Column(Integer)
    created_at = Column(DateTime(timezone=True), nullable=False)


class ToolCalls(Base):
    __tablename__ = "tool_calls"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer)
    tool_id = Column(Integer)
    arguments = Column(JSONB)
    result = Column(JSONB)
    status = Column(Text)
    approved_by = Column(Text)
    created_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True))


class IntegrationCredentials(Base):
    __tablename__ = "integration_credentials"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    integration_id = Column(Integer, nullable=False)
    token = Column(Text, nullable=False)
    expires_at = Column(DateTime(timezone=True))
    scopes = Column(Text)
    created_at = Column(DateTime(timezone=True))
    updated_at = Column(DateTime(timezone=True))


class PushSubscriptions(Base):
    __tablename__ = "push_subscriptions"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    endpoint = Column(Text, nullable=False)
    p256dh = Column(Text, nullable=False)
    auth = Column(Text, nullable=False)
    device = Column(Text)
    created_at = Column(DateTime(timezone=True), nullable=False)


class Reminders(Base):
    __tablename__ = "reminders"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    text = Column(Text, nullable=False)
    due_at = Column(DateTime(timezone=True), nullable=False)
    notify_at = Column(DateTime(timezone=True))
    done_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), nullable=False)


class ModeChanges(Base):
    __tablename__ = "mode_changes"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    mode = Column(Text, nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True))
    changed_by = Column(Text)


class Phrases(Base):
    __tablename__ = "phrases"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    phrase = Column(Text, nullable=False)
    request = Column(Text, nullable=False)
    on_button = Column(Boolean)
    created_at = Column(DateTime(timezone=True), nullable=False)


class Tasks(Base):
    __tablename__ = "tasks"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    title = Column(Text, nullable=False)
    notes = Column(Text)
    project = Column(Text)
    due_on = Column(Date)
    repeats = Column(Text)
    important = Column(Boolean, nullable=False)
    minutes = Column(Integer)
    done_on = Column(Date)
    closed_at = Column(DateTime(timezone=True))
    source = Column(Text, nullable=False)
    source_id = Column(Text)
    source_url = Column(Text)
    created_at = Column(DateTime(timezone=True), nullable=False)
    updated_at = Column(DateTime(timezone=True))


class FocusSessions(Base):
    __tablename__ = "focus_sessions"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    task_ids = Column(ARRAY(Integer), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False)
    until_at = Column(DateTime(timezone=True))
    ended_at = Column(DateTime(timezone=True))
    hardcore = Column(Boolean, nullable=False)


class FocusUses(Base):
    __tablename__ = "focus_uses"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, nullable=False)
    kind = Column(Text, nullable=False)
    target = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    seconds = Column(Integer, nullable=False)
    last_at = Column(DateTime(timezone=True), nullable=False)


class FocusRulings(Base):
    __tablename__ = "focus_rulings"
    __table_args__ = {"schema": "thea"}

    id = Column(Integer, primary_key=True)
    kind = Column(Text, nullable=False)
    target = Column(Text, nullable=False)
    title = Column(Text, nullable=False)
    fits = Column(Boolean, nullable=False)
    tasks = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False)
