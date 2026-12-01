CREATE TABLE IF NOT EXISTS adherence_logs (
    event_id UUID PRIMARY KEY,
    patient_id UUID NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('medication', 'measurement')),
    message TEXT NOT NULL,
    delivery_sent BOOLEAN NOT NULL DEFAULT FALSE,
    session_id UUID UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'clarifying', 'closed', 'escalated')),
    skip_reason_tag TEXT
        CHECK (skip_reason_tag IN ('forgot', 'side_effect', 'out_of_pills', 'felt_fine', 'other')),
    patient_replies SMALLINT NOT NULL DEFAULT 0 CHECK (patient_replies BETWEEN 0 AND 3),
    escalation TEXT CHECK (escalation IN ('SYMPTOM_RED', 'SYSTEMATIC_REFUSAL'))
);
