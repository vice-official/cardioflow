INSERT INTO daily_stats (
    patient_id, day, planned_measurements, completed_measurements, missed_doses,
    morning_systolic_avg, evening_systolic_avg, alert_count, synthetic
)
SELECT
    '00000000-0000-4000-8000-000000000001'::uuid,
    DATE '2026-11-16' + day_number,
    2,
    CASE WHEN day_number = 0 THEN 1 ELSE 2 END,
    CASE WHEN day_number IN (0, 13) THEN 1 ELSE 0 END,
    CASE WHEN day_number < 7 THEN 120 ELSE 124 END,
    CASE WHEN day_number < 7 THEN 130 ELSE 128 END,
    CASE WHEN day_number = 13 THEN 1 ELSE 0 END,
    TRUE
FROM generate_series(0, 13) AS days(day_number)
ON CONFLICT (patient_id, day) DO NOTHING;
