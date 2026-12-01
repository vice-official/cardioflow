CREATE TABLE IF NOT EXISTS adherence_reply_receipts (
    session_id UUID NOT NULL REFERENCES adherence_logs (session_id) ON DELETE CASCADE,
    reply_id UUID NOT NULL,
    turn SMALLINT NOT NULL CHECK (turn BETWEEN 1 AND 3),
    result JSONB NOT NULL CHECK (jsonb_typeof(result) = 'object'),
    PRIMARY KEY (session_id, reply_id),
    UNIQUE (session_id, turn)
);
