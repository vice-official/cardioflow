CREATE TABLE IF NOT EXISTS scheduled_actions (
    event_id UUID PRIMARY KEY,
    patient_id UUID NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('medication', 'measurement')),
    closes_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_scheduled_actions_uncompleted
ON scheduled_actions (closes_at, event_id) WHERE completed_at IS NULL;
