-- Generic time series behind the stats dashboard: one sample per row
CREATE TABLE stats.metrics (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    area TEXT NOT NULL,
    name TEXT NOT NULL,
    value NUMERIC NOT NULL,
    unit TEXT,
    occurred_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL
);
