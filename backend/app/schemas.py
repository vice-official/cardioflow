from datetime import date, datetime
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field, model_validator


class DoctorLoginRequest(BaseModel):
    email: str
    password: str


class DoctorLoginResponse(BaseModel):
    access_token: str
    doctor_id: UUID
    clinic_id: UUID
    full_name: str
    role: str


class PatientEnrollRequest(BaseModel):
    invite_code: str
    phone: str
    consent_accepted: bool


class PatientEnrollResponse(BaseModel):
    access_token: str
    patient_id: UUID
    full_name: str


class BpReadingCreate(BaseModel):
    systolic: int = Field(..., ge=50, le=300)
    diastolic: int = Field(..., ge=30, le=200)
    pulse: int | None = Field(None, ge=30, le=250)
    period: Literal["morning", "evening", "extra"] = "morning"
    measured_at: datetime | None = None

    @model_validator(mode="after")
    def check_sys_gt_dia(self):
        if self.systolic <= self.diastolic:
            raise ValueError("Систолическое давление должно быть выше диастолического")
        return self


class BpReadingResponse(BaseModel):
    measured_at: datetime
    systolic: int
    diastolic: int
    pulse: int | None
    period: str
    in_target_range: bool
    patient_feedback: str
    escalation_triggered: bool


class MedicationLogCreate(BaseModel):
    medication_id: UUID
    scheduled_date: date
    period: Literal["morning", "evening"]
    status: Literal["taken", "missed", "pending"]
    skip_reason_tag: Literal["forgot", "side_effect", "out_of_pills", "felt_fine", "other"] | None = None
    patient_comment: str | None = None


class AiReplyRequest(BaseModel):
    session_id: str | None = None
    message_text: str
    quick_reply_tag: Literal["forgot", "side_effect", "out_of_pills", "felt_fine", "other"] | None = None


class AiReplyResponse(BaseModel):
    agent_reply: str
    detected_tag: str
    escalated_to_doctor: bool
    is_closed: bool


class ResolveEscalationRequest(BaseModel):
    resolution_type: Literal["visit_scheduled", "teleconsult", "false_alarm"]
    doctor_note: str = ""
