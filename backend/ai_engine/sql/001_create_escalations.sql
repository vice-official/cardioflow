CREATE TABLE IF NOT EXISTS escalations (
    event_id UUID PRIMARY KEY,
    session_id UUID NOT NULL UNIQUE,
    priority TEXT NOT NULL DEFAULT 'RED' CHECK (priority = 'RED'),
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
