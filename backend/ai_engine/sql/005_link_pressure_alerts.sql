ALTER TABLE escalations
    ALTER COLUMN session_id DROP NOT NULL,
    ADD COLUMN IF NOT EXISTS pressure_trigger TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'escalations'::regclass AND conname = 'escalations_trigger_origin'
    ) THEN
        ALTER TABLE escalations ADD CONSTRAINT escalations_trigger_origin CHECK (
            (session_id IS NOT NULL AND pressure_trigger IS NULL)
            OR (
                session_id IS NULL
                AND pressure_trigger IS NOT NULL
                AND pressure_trigger IN ('ABSOLUTE', 'TREND', 'BOTH')
            )
        );
    END IF;
END
$$;
