export type Severity = 'red' | 'yellow' | 'green';

export interface TriagePatientItem {
  patient_id: string;
  full_name: string;
  age: number;
  gender: string;
  severity: Severity;
  last_bp: string;
  last_pulse: number | null;
  last_measured_at: string | null;
  target_bp: string;
  completion_pct_14d: number;
  missed_doses_14d: number;
  top_escalation: {
    id: string;
    trigger_rule: string;
    description: string;
  } | null;
}

export interface CohortPatientItem {
  patient_id: string;
  full_name: string;
  age: number;
  gender: string;
  phone: string;
  invite_code: string | null;
  severity: Severity;
  monitoring_status: string;
  target_bp: string;
  last_bp: string;
  avg_bp_14d: string;
  completion_pct_14d: number;
  medications: string[];
  active_alerts_count: number;
}

export interface PatientSummary {
  patient_id: string;
  full_name: string;
  age: number;
  phone: string;
  target_bp: { systolic: number; diastolic: number };
  alert_threshold: { systolic: number; diastolic: number };
  metrics: {
    period_days: number;
    measurement_completion_pct: number;
    missed_doses_count: number;
    avg_morning_bp: string;
    avg_evening_bp: string;
    alert_threshold_hits: number;
  };
  ai_clinical_highlights: string[];
  chart_series: Array<{
    date: string;
    sys_morning: number | null;
    dia_morning: number | null;
    sys_evening: number | null;
    dia_evening: number | null;
    is_alert: boolean;
  }>;
  medications: Array<{
    id: string;
    drug_name: string;
    dosage: string;
    schedule_period: string;
  }>;
  missed_logs: Array<{
    id: string;
    date: string;
    period: string;
    drug_name: string;
    skip_reason_tag: string;
    comment: string;
  }>;
  active_escalations: Array<{
    id: string;
    severity: Severity;
    trigger_rule: string;
    description: string;
    created_at: string;
  }>;
}

export interface ClinicAnalyticsData {
  kpi: {
    total_patients: number;
    target_control_pct: number;
    total_readings_14d: number;
    unresolved_alerts: number;
  };
  trend_series: Array<{
    date: string;
    avg_sys: number;
    avg_dia: number;
    alerts: number;
  }>;
  patient_bars: Array<{
    name: string;
    avg_sys: number;
    avg_dia: number;
    target_sys: number;
    adherence_pct: number;
  }>;
  escalations_history: Array<{
    id: string;
    patient_id: string;
    patient_name: string;
    severity: Severity;
    trigger_rule: string;
    description: string;
    is_resolved: boolean;
    resolution_type: string | null;
    doctor_note: string | null;
    created_at: string;
  }>;
}
