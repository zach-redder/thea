-- Core THEA system settings including model, wake word, voice and behavior toggles
CREATE TABLE thea.config (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT,
    version TEXT,
    voice TEXT,
    response_style TEXT,
    wake_word TEXT,
    is_listening BOOLEAN,
    default_model TEXT,
    fast_model TEXT,
    max_context_tokens INTEGER,
    temperature NUMERIC,
    max_response_length INTEGER,
    location TEXT,
    timezone TEXT,
    units TEXT,
    privacy_mode BOOLEAN,
    do_not_disturb BOOLEAN,
    do_not_disturb_start TIME,
    do_not_disturb_end TIME,
    notes TEXT,
    updated_at TIMESTAMPTZ,
    morning_brief_at TIME,
    comments_unasked BOOLEAN
);

-- System prompts per context that define how THEA thinks and responds
CREATE TABLE thea.prompts (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL,
    context TEXT,
    prompt TEXT NOT NULL,
    active BOOLEAN NOT NULL,
    notes TEXT,
    updated_at TIMESTAMPTZ
);

-- External service connections including Notion, Spotify, Plaid and Google Calendar
CREATE TABLE thea.integrations (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT,
    enabled BOOLEAN,
    api_endpoint TEXT,
    auth_type TEXT,
    scopes TEXT[],
    last_synced TIMESTAMPTZ,
    status TEXT,
    notes TEXT,
    updated_at TIMESTAMPTZ
);

-- Functions THEA can call during conversations with confirmation requirements
CREATE TABLE thea.tools (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    integration_id INTEGER,
    schema JSONB,
    enabled BOOLEAN,
    requires_confirm BOOLEAN,
    notes TEXT,
    updated_at TIMESTAMPTZ,
    FOREIGN KEY (integration_id) REFERENCES thea.integrations(id)
);

-- Distilled episodic memories from conversations and ambient events, embedded for semantic recall
CREATE TABLE thea.memories (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    content TEXT NOT NULL,
    embedding VECTOR(1024),
    occurred_at TIMESTAMPTZ,
    source TEXT,
    related_table TEXT,
    related_id INTEGER,
    salience INTEGER,
    status TEXT,
    superseded_by INTEGER,
    last_recalled_at TIMESTAMPTZ,
    notes TEXT,
    created_at TIMESTAMPTZ,
    FOREIGN KEY (superseded_by) REFERENCES thea.memories(id)
);

-- A conversation session with THEA; one session can move between surfaces (web, phone, voice, desktop)
CREATE TABLE thea.conversations (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel TEXT NOT NULL,
    room TEXT,
    started_at TIMESTAMPTZ NOT NULL,
    last_active_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    summary TEXT,
    private BOOLEAN
);

-- Every user and assistant turn in a conversation, with model, token and latency accounting
CREATE TABLE thea.messages (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    channel TEXT,
    model TEXT,
    tokens_in INTEGER,
    tokens_out INTEGER,
    cache_read_tokens INTEGER,
    cache_write_tokens INTEGER,
    latency_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES thea.conversations(id)
);

-- Audit log of every tool THEA called or asked to call, with arguments, result and approval status
CREATE TABLE thea.tool_calls (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id INTEGER,
    tool_id INTEGER,
    arguments JSONB,
    result JSONB,
    status TEXT,
    approved_by TEXT,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    FOREIGN KEY (conversation_id) REFERENCES thea.conversations(id),
    FOREIGN KEY (tool_id) REFERENCES thea.tools(id)
);

-- Encrypted OAuth tokens for connected accounts, one row per integration (ADR 0009)
CREATE TABLE thea.integration_credentials (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    integration_id INTEGER NOT NULL,
    token TEXT NOT NULL,
    expires_at TIMESTAMPTZ,
    scopes TEXT,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    FOREIGN KEY (integration_id) REFERENCES thea.integrations(id)
);

-- Devices that get notifications: one row per browser or installed app
CREATE TABLE thea.push_subscriptions (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    endpoint TEXT NOT NULL,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    device TEXT,
    created_at TIMESTAMPTZ NOT NULL
);

-- Reminders and timers: something to say at a set time
CREATE TABLE thea.reminders (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    text TEXT NOT NULL,
    due_at TIMESTAMPTZ NOT NULL,
    notify_at TIMESTAMPTZ,
    done_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL
);

-- Which mode she was in and when: one row per stretch, the open one is now
CREATE TABLE thea.mode_changes (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    mode TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ,
    changed_by TEXT
);

-- Phrases that stand for a request when they are all that is said
CREATE TABLE thea.phrases (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    phrase TEXT NOT NULL,
    request TEXT NOT NULL,
    on_button BOOLEAN,
    created_at TIMESTAMPTZ NOT NULL
);

-- What Zach has to do: one-time tasks and daily ones
CREATE TABLE thea.tasks (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    title TEXT NOT NULL,
    notes TEXT,
    project TEXT,
    due_on DATE,
    repeats TEXT,
    important BOOLEAN NOT NULL,
    minutes INTEGER,
    done_on DATE,
    closed_at TIMESTAMPTZ,
    source TEXT NOT NULL,
    source_id TEXT,
    source_url TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ
);

-- Focus sessions: which tasks, from when to when
CREATE TABLE thea.focus_sessions (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_ids INTEGER[] NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    until_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    hardcore BOOLEAN NOT NULL
);

-- What a focus session was spent in: programs and pages
CREATE TABLE thea.focus_uses (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    session_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    title TEXT NOT NULL,
    seconds INTEGER NOT NULL,
    last_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (session_id) REFERENCES thea.focus_sessions(id)
);

-- What he said does or does not belong to his work
CREATE TABLE thea.focus_rulings (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    title TEXT NOT NULL,
    fits BOOLEAN NOT NULL,
    tasks TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
