CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "timescaledb";

CREATE TABLE IF NOT EXISTS clinics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255) NOT NULL,
    region_code VARCHAR(20),
    ehr_system_type VARCHAR(50) DEFAULT 'none',
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS doctors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    clinic_id UUID NOT NULL REFERENCES clinics(id) ON DELETE RESTRICT,
    full_name VARCHAR(255) NOT NULL,
    email VARCHAR(255) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role VARCHAR(30) NOT NULL DEFAULT 'doctor',
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS patient_identities (
    patient_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name TEXT NOT NULL,
    birth_date DATE NOT NULL,
    gender VARCHAR(10) NOT NULL,
    phone VARCHAR(20) UNIQUE NOT NULL,
    invite_code VARCHAR(24) UNIQUE,
    invite_expires_at TIMESTAMPTZ,
    consent_signed_at TIMESTAMPTZ,
    consent_version VARCHAR(20) DEFAULT 'v1.0',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS clinical_profiles (
    patient_id UUID PRIMARY KEY REFERENCES patient_identities(patient_id) ON DELETE CASCADE,
    clinic_id UUID NOT NULL REFERENCES clinics(id),
    doctor_id UUID NOT NULL REFERENCES doctors(id),
    target_sys INT NOT NULL DEFAULT 130 CHECK (target_sys BETWEEN 90 AND 180),
    target_dia INT NOT NULL DEFAULT 80 CHECK (target_dia BETWEEN 50 AND 120),
    alert_sys_threshold INT NOT NULL DEFAULT 160,
    alert_dia_threshold INT NOT NULL DEFAULT 100,
    morning_window_end TIME NOT NULL DEFAULT '11:00',
    evening_window_end TIME NOT NULL DEFAULT '22:00',
    timezone VARCHAR(50) NOT NULL DEFAULT 'Europe/Moscow',
    monitoring_status VARCHAR(20) NOT NULL DEFAULT 'active',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS medications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id UUID NOT NULL REFERENCES clinical_profiles(patient_id) ON DELETE CASCADE,
    drug_name VARCHAR(150) NOT NULL,
    dosage VARCHAR(50) NOT NULL,
    schedule_period VARCHAR(20) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT true,
    started_at DATE NOT NULL DEFAULT CURRENT_DATE,
    ended_at DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS adherence_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id UUID NOT NULL REFERENCES clinical_profiles(patient_id) ON DELETE CASCADE,
    medication_id UUID NOT NULL REFERENCES medications(id) ON DELETE CASCADE,
    scheduled_date DATE NOT NULL,
    period VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL,
    skip_reason_tag VARCHAR(50),
    patient_comment TEXT,
    logged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (medication_id, scheduled_date, period)
);

CREATE TABLE IF NOT EXISTS bp_readings (
    measured_at TIMESTAMPTZ NOT NULL,
    patient_id UUID NOT NULL REFERENCES clinical_profiles(patient_id) ON DELETE CASCADE,
    systolic INT NOT NULL CHECK (systolic BETWEEN 50 AND 300),
    diastolic INT NOT NULL CHECK (diastolic BETWEEN 30 AND 200),
    pulse INT CHECK (pulse BETWEEN 30 AND 250),
    period VARCHAR(20) NOT NULL,
    source VARCHAR(20) NOT NULL DEFAULT 'manual',
    is_above_target BOOLEAN NOT NULL DEFAULT false,
    is_alert_trigger BOOLEAN NOT NULL DEFAULT false,
    CONSTRAINT chk_sys_gt_dia CHECK (systolic > diastolic),
    PRIMARY KEY (patient_id, measured_at)
);

SELECT create_hypertable('bp_readings', 'measured_at', chunk_time_interval => INTERVAL '7 days', if_not_exists => TRUE);

CREATE TABLE IF NOT EXISTS escalations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id UUID NOT NULL REFERENCES clinical_profiles(patient_id) ON DELETE CASCADE,
    clinic_id UUID NOT NULL REFERENCES clinics(id),
    severity VARCHAR(10) NOT NULL,
    trigger_rule VARCHAR(100) NOT NULL,
    description TEXT NOT NULL,
    is_resolved BOOLEAN NOT NULL DEFAULT false,
    resolution_type VARCHAR(50),
    doctor_note TEXT,
    resolved_by UUID REFERENCES doctors(id),
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    actor_id UUID NOT NULL,
    actor_role VARCHAR(20) NOT NULL,
    action VARCHAR(60) NOT NULL,
    target_patient_id UUID NOT NULL,
    request_id VARCHAR(64),
    ip_address VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
