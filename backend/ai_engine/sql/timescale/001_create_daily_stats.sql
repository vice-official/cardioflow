CREATE TABLE IF NOT EXISTS daily_stats (
    patient_id UUID NOT NULL,
    day DATE NOT NULL,
    planned_measurements INTEGER NOT NULL CHECK (planned_measurements >= 0),
    completed_measurements INTEGER NOT NULL
        CHECK (completed_measurements BETWEEN 0 AND planned_measurements),
    missed_doses INTEGER NOT NULL CHECK (missed_doses >= 0),
    morning_systolic_avg DOUBLE PRECISION,
    evening_systolic_avg DOUBLE PRECISION,
    alert_count INTEGER NOT NULL CHECK (alert_count >= 0),
    synthetic BOOLEAN NOT NULL CHECK (synthetic IS TRUE),
    PRIMARY KEY (patient_id, day)
);

SELECT create_hypertable(
    'daily_stats',
    by_range('day', INTERVAL '7 days'),
    if_not_exists => TRUE
);
