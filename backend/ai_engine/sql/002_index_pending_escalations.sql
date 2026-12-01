CREATE INDEX IF NOT EXISTS escalations_pending_order_idx
    ON escalations (created_at, event_id)
    WHERE status = 'pending';
