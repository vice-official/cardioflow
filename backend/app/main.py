import asyncio
import json
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.core.database import AsyncSessionLocal, Base, engine, get_db
from app.core.events import redis_client
from app.core.security import create_access_token, require_role, verify_password
from app.models import (
    AdherenceLog,
    AuditLog,
    BpReading,
    ClinicalProfile,
    Doctor,
    Escalation,
    Medication,
    PatientIdentity,
)
from app.modules.ai_adapter import ai_agent_adapter
from app.modules.rules_engine import evaluate_bp_rules
from app.schemas import (
    AiReplyRequest,
    AiReplyResponse,
    BpReadingCreate,
    BpReadingResponse,
    DoctorLoginRequest,
    DoctorLoginResponse,
    MedicationLogCreate,
    PatientEnrollRequest,
    PatientEnrollResponse,
    ResolveEscalationRequest,
)
from app.seed import seed_demo_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        await seed_demo_data(db)
    yield


app = FastAPI(
    title="CardioFlow API",
    version="1.0.0",
    description="API платформы удаленного мониторинга пациентов с гипертонией",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "cardioflow-backend"}


# --- AUTH ---
@app.post("/api/v1/auth/doctor/login", response_model=DoctorLoginResponse)
async def doctor_login(payload: DoctorLoginRequest, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(Doctor).where(Doctor.email == payload.email, Doctor.is_active == True))
    doctor = res.scalar_one_or_none()
    if not doctor or not verify_password(payload.password, doctor.password_hash):
        raise HTTPException(status_code=401, detail="Неверный email или пароль врача")
    token = create_access_token(
        subject=str(doctor.id),
        role=doctor.role,
        extra={"clinic_id": str(doctor.clinic_id), "full_name": doctor.full_name},
    )
    return DoctorLoginResponse(
        access_token=token,
        doctor_id=doctor.id,
        clinic_id=doctor.clinic_id,
        full_name=doctor.full_name,
        role=doctor.role,
    )


@app.post("/api/v1/auth/patient/enroll", response_model=PatientEnrollResponse)
async def patient_enroll(payload: PatientEnrollRequest, db: AsyncSession = Depends(get_db)):
    if not payload.consent_accepted:
        raise HTTPException(status_code=400, detail="Необходимо принять информированное согласие")
    res = await db.execute(
        select(PatientIdentity).where(PatientIdentity.invite_code == payload.invite_code.strip())
    )
    patient = res.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Инвайт-код не найден")
    if not patient.consent_signed_at:
        patient.consent_signed_at = datetime.now(timezone.utc)
    await db.commit()
    token = create_access_token(
        subject=str(patient.patient_id),
        role="patient",
        extra={"full_name": patient.full_name},
    )
    return PatientEnrollResponse(
        access_token=token,
        patient_id=patient.patient_id,
        full_name=patient.full_name,
    )


# --- PATIENT CONTOUR ---
@app.get("/api/v1/patient/today")
async def get_patient_today(
    user: dict = Depends(require_role(["patient"])),
    db: AsyncSession = Depends(get_db),
):
    patient_id = UUID(user["sub"])
    prof_res = await db.execute(select(ClinicalProfile).where(ClinicalProfile.patient_id == patient_id))
    profile = prof_res.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Профиль пациента не найден")

    ident_res = await db.execute(select(PatientIdentity).where(PatientIdentity.patient_id == patient_id))
    ident = ident_res.scalar_one()

    last_bp_res = await db.execute(
        select(BpReading)
        .where(BpReading.patient_id == patient_id)
        .order_by(desc(BpReading.measured_at))
        .limit(1)
    )
    last_bp = last_bp_res.scalar_one_or_none()

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    today_bp_res = await db.execute(
        select(BpReading).where(BpReading.patient_id == patient_id, BpReading.measured_at >= today_start)
    )
    today_bps = today_bp_res.scalars().all()

    meds_res = await db.execute(
        select(Medication).where(Medication.patient_id == patient_id, Medication.is_active == True)
    )
    meds = meds_res.scalars().all()

    today_date = date.today()
    logs_res = await db.execute(
        select(AdherenceLog).where(
            AdherenceLog.patient_id == patient_id, AdherenceLog.scheduled_date == today_date
        )
    )
    today_logs = {log.medication_id: log.status for log in logs_res.scalars().all()}

    recent_res = await db.execute(
        select(BpReading)
        .where(BpReading.patient_id == patient_id)
        .order_by(desc(BpReading.measured_at))
        .limit(10)
    )
    recent_readings = [
        {
            "measured_at": r.measured_at.isoformat(),
            "systolic": r.systolic,
            "diastolic": r.diastolic,
            "pulse": r.pulse,
            "period": r.period,
            "is_above_target": r.is_above_target,
        }
        for r in recent_res.scalars().all()
    ]

    return {
        "patient_id": str(patient_id),
        "full_name": ident.full_name,
        "target_bp": {"systolic": profile.target_sys, "diastolic": profile.target_dia},
        "last_reading": {
            "systolic": last_bp.systolic,
            "diastolic": last_bp.diastolic,
            "pulse": last_bp.pulse,
            "measured_at": last_bp.measured_at.isoformat(),
            "in_target": not last_bp.is_above_target,
        }
        if last_bp
        else None,
        "slots": {
            "morning": any(b.period == "morning" for b in today_bps),
            "evening": any(b.period == "evening" for b in today_bps),
        },
        "medications": [
            {
                "id": str(m.id),
                "drug_name": m.drug_name,
                "dosage": m.dosage,
                "schedule_period": m.schedule_period,
                "today_status": today_logs.get(m.id, "pending"),
            }
            for m in meds
        ],
        "recent_readings": recent_readings,
    }


@app.post("/api/v1/telemetry/bp", response_model=BpReadingResponse, status_code=201)
async def post_bp_reading(
    payload: BpReadingCreate,
    user: dict = Depends(require_role(["patient"])),
    db: AsyncSession = Depends(get_db),
):
    patient_id = UUID(user["sub"])
    prof_res = await db.execute(select(ClinicalProfile).where(ClinicalProfile.patient_id == patient_id))
    profile = prof_res.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Профиль не найден")

    measured_at = payload.measured_at or datetime.now(timezone.utc)
    is_above = payload.systolic > profile.target_sys or payload.diastolic > profile.target_dia
    is_alert = payload.systolic >= profile.alert_sys_threshold or payload.diastolic >= profile.alert_dia_threshold

    reading = BpReading(
        measured_at=measured_at,
        patient_id=patient_id,
        systolic=payload.systolic,
        diastolic=payload.diastolic,
        pulse=payload.pulse,
        period=payload.period,
        source="manual",
        is_above_target=is_above,
        is_alert_trigger=is_alert,
    )
    db.add(reading)
    await db.flush()

    esc_triggered, feedback = await evaluate_bp_rules(db, profile, payload.systolic, payload.diastolic)
    await db.commit()

    return BpReadingResponse(
        measured_at=measured_at,
        systolic=payload.systolic,
        diastolic=payload.diastolic,
        pulse=payload.pulse,
        period=payload.period,
        in_target_range=not is_above,
        patient_feedback=feedback,
        escalation_triggered=esc_triggered,
    )


@app.post("/api/v1/telemetry/medication")
async def post_medication_log(
    payload: MedicationLogCreate,
    user: dict = Depends(require_role(["patient"])),
    db: AsyncSession = Depends(get_db),
):
    patient_id = UUID(user["sub"])
    existing_res = await db.execute(
        select(AdherenceLog).where(
            AdherenceLog.medication_id == payload.medication_id,
            AdherenceLog.scheduled_date == payload.scheduled_date,
            AdherenceLog.period == payload.period,
        )
    )
    log = existing_res.scalar_one_or_none()
    if log:
        log.status = payload.status
        log.skip_reason_tag = payload.skip_reason_tag
        log.patient_comment = payload.patient_comment
        log.logged_at = datetime.now(timezone.utc)
    else:
        log = AdherenceLog(
            patient_id=patient_id,
            medication_id=payload.medication_id,
            scheduled_date=payload.scheduled_date,
            period=payload.period,
            status=payload.status,
            skip_reason_tag=payload.skip_reason_tag,
            patient_comment=payload.patient_comment,
        )
        db.add(log)

    await db.commit()
    return {"status": "logged", "medication_id": str(payload.medication_id), "new_status": payload.status}


@app.post("/api/v1/ai/adherence/reply", response_model=AiReplyResponse)
async def post_ai_reply(
    payload: AiReplyRequest,
    user: dict = Depends(require_role(["patient"])),
    db: AsyncSession = Depends(get_db),
):
    patient_id = UUID(user["sub"])
    response = ai_agent_adapter.process_patient_reply(payload)

    if response.escalated_to_doctor:
        prof_res = await db.execute(select(ClinicalProfile).where(ClinicalProfile.patient_id == patient_id))
        profile = prof_res.scalar_one_or_none()
        if profile:
            sev = "red" if response.detected_tag == "side_effect" else "yellow"
            rule = "SIDE_EFFECT_REPORTED" if sev == "red" else "OUT_OF_PILLS"
            esc = Escalation(
                patient_id=patient_id,
                clinic_id=profile.clinic_id,
                severity=sev,
                trigger_rule=rule,
                description=f"Сообщение пациента ассистенту: «{payload.message_text}»",
            )
            db.add(esc)
            await db.commit()

    return response


# --- DOCTOR CONTOUR ---
@app.get("/api/v1/doctor/triage")
async def get_doctor_triage(
    severity: str | None = Query(None),
    search: str | None = Query(None),
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    clinic_id = UUID(user["clinic_id"])
    rows = await db.execute(
        select(ClinicalProfile, PatientIdentity)
        .join(PatientIdentity, ClinicalProfile.patient_id == PatientIdentity.patient_id)
        .where(ClinicalProfile.clinic_id == clinic_id)
    )
    patients = rows.all()

    counts = {"red": 0, "yellow": 0, "green": 0}
    items = []
    fourteen_days_ago = datetime.now(timezone.utc) - timedelta(days=14)

    for profile, ident in patients:
        if search and search.lower() not in ident.full_name.lower():
            continue

        esc_res = await db.execute(
            select(Escalation)
            .where(Escalation.patient_id == profile.patient_id, Escalation.is_resolved == False)
            .order_by(desc(Escalation.created_at))
        )
        active_escs = esc_res.scalars().all()
        pat_sev = "green"
        if any(e.severity == "red" for e in active_escs):
            pat_sev = "red"
        elif any(e.severity == "yellow" for e in active_escs):
            pat_sev = "yellow"

        counts[pat_sev] += 1
        if severity and pat_sev not in severity.split(","):
            continue

        bp_res = await db.execute(
            select(BpReading)
            .where(BpReading.patient_id == profile.patient_id, BpReading.measured_at >= fourteen_days_ago)
            .order_by(desc(BpReading.measured_at))
        )
        bps = bp_res.scalars().all()
        last_bp = bps[0] if bps else None
        completion_pct = min(100, round((len(bps) / 28) * 100))

        missed_res = await db.execute(
            select(func.count(AdherenceLog.id)).where(
                AdherenceLog.patient_id == profile.patient_id,
                AdherenceLog.status == "missed",
                AdherenceLog.scheduled_date >= date.today() - timedelta(days=14),
            )
        )
        missed_count = missed_res.scalar() or 0

        age = date.today().year - ident.birth_date.year
        items.append(
            {
                "patient_id": str(profile.patient_id),
                "full_name": ident.full_name,
                "age": age,
                "gender": ident.gender,
                "severity": pat_sev,
                "last_bp": f"{last_bp.systolic}/{last_bp.diastolic}" if last_bp else "—",
                "last_pulse": last_bp.pulse if last_bp else None,
                "last_measured_at": last_bp.measured_at.isoformat() if last_bp else None,
                "target_bp": f"{profile.target_sys}/{profile.target_dia}",
                "completion_pct_14d": completion_pct,
                "missed_doses_14d": missed_count,
                "top_escalation": {
                    "id": str(active_escs[0].id),
                    "trigger_rule": active_escs[0].trigger_rule,
                    "description": active_escs[0].description,
                }
                if active_escs
                else None,
            }
        )

    sev_rank = {"red": 0, "yellow": 1, "green": 2}
    items.sort(key=lambda x: sev_rank[x["severity"]])
    return {"counts": counts, "items": items}


@app.get("/api/v1/doctor/patients/{patient_id}/summary")
async def get_patient_summary(
    patient_id: UUID,
    days: int = Query(14, ge=7, le=30),
    request: Request = None,
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    clinic_id = UUID(user["clinic_id"])
    row = await db.execute(
        select(ClinicalProfile, PatientIdentity)
        .join(PatientIdentity, ClinicalProfile.patient_id == PatientIdentity.patient_id)
        .where(ClinicalProfile.patient_id == patient_id, ClinicalProfile.clinic_id == clinic_id)
    )
    pair = row.first()
    if not pair:
        raise HTTPException(status_code=404, detail="Пациент не найден в вашей клинике")
    profile, ident = pair

    # Write immutable audit log
    db.add(
        AuditLog(
            actor_id=UUID(user["sub"]),
            actor_role=user["role"],
            action="VIEW_PATIENT_SUMMARY",
            target_patient_id=patient_id,
            ip_address=request.client.host if request and request.client else None,
        )
    )

    since = datetime.now(timezone.utc) - timedelta(days=days)
    bp_res = await db.execute(
        select(BpReading)
        .where(BpReading.patient_id == patient_id, BpReading.measured_at >= since)
        .order_by(BpReading.measured_at.asc())
    )
    bps = bp_res.scalars().all()

    morning_bps = [b for b in bps if b.period == "morning"]
    evening_bps = [b for b in bps if b.period == "evening"]

    avg_m_sys = round(sum(b.systolic for b in morning_bps) / len(morning_bps)) if morning_bps else 0
    avg_m_dia = round(sum(b.diastolic for b in morning_bps) / len(morning_bps)) if morning_bps else 0
    avg_e_sys = round(sum(b.systolic for b in evening_bps) / len(evening_bps)) if evening_bps else 0
    avg_e_dia = round(sum(b.diastolic for b in evening_bps) / len(evening_bps)) if evening_bps else 0

    adh_res = await db.execute(
        select(AdherenceLog, Medication)
        .join(Medication, AdherenceLog.medication_id == Medication.id)
        .where(AdherenceLog.patient_id == patient_id, AdherenceLog.scheduled_date >= date.today() - timedelta(days=days))
        .order_by(desc(AdherenceLog.scheduled_date))
    )
    adh_rows = adh_res.all()
    missed_logs = [
        {
            "id": str(log.id),
            "date": log.scheduled_date.isoformat(),
            "period": log.period,
            "drug_name": f"{med.drug_name} {med.dosage}",
            "skip_reason_tag": log.skip_reason_tag or "other",
            "comment": log.patient_comment or "Причина не уточнена",
        }
        for log, med in adh_rows
        if log.status == "missed"
    ]

    metrics = {
        "period_days": days,
        "measurement_completion_pct": min(100, round((len(bps) / (days * 2)) * 100)),
        "missed_doses_count": len(missed_logs),
        "avg_morning_bp": f"{avg_m_sys}/{avg_m_dia}" if avg_m_sys else "—",
        "avg_evening_bp": f"{avg_e_sys}/{avg_e_dia}" if avg_e_sys else "—",
        "alert_threshold_hits": sum(1 for b in bps if b.is_alert_trigger),
    }

    by_day: dict[str, dict] = {}
    for b in bps:
        d_str = b.measured_at.strftime("%Y-%m-%d")
        entry = by_day.setdefault(
            d_str,
            {
                "date": d_str,
                "sys_morning": None,
                "dia_morning": None,
                "sys_evening": None,
                "dia_evening": None,
                "is_alert": False,
            },
        )
        if b.period == "morning":
            entry["sys_morning"] = b.systolic
            entry["dia_morning"] = b.diastolic
        else:
            entry["sys_evening"] = b.systolic
            entry["dia_evening"] = b.diastolic
        if b.is_alert_trigger:
            entry["is_alert"] = True

    meds_res = await db.execute(select(Medication).where(Medication.patient_id == patient_id, Medication.is_active == True))
    medications = [
        {
            "id": str(m.id),
            "drug_name": m.drug_name,
            "dosage": m.dosage,
            "schedule_period": m.schedule_period,
        }
        for m in meds_res.scalars().all()
    ]

    esc_res = await db.execute(
        select(Escalation)
        .where(Escalation.patient_id == patient_id, Escalation.is_resolved == False)
        .order_by(desc(Escalation.created_at))
    )
    active_escs = [
        {
            "id": str(e.id),
            "severity": e.severity,
            "trigger_rule": e.trigger_rule,
            "description": e.description,
            "created_at": e.created_at.isoformat(),
        }
        for e in esc_res.scalars().all()
    ]

    await db.commit()

    return {
        "patient_id": str(patient_id),
        "full_name": ident.full_name,
        "age": date.today().year - ident.birth_date.year,
        "phone": ident.phone,
        "target_bp": {"systolic": profile.target_sys, "diastolic": profile.target_dia},
        "alert_threshold": {"systolic": profile.alert_sys_threshold, "diastolic": profile.alert_dia_threshold},
        "metrics": metrics,
        "ai_clinical_highlights": ai_agent_adapter.build_doctor_highlights(metrics),
        "chart_series": list(by_day.values()),
        "medications": medications,
        "missed_logs": missed_logs,
        "active_escalations": active_escs,
    }


@app.patch("/api/v1/doctor/escalations/{escalation_id}/resolve")
async def resolve_escalation(
    escalation_id: UUID,
    payload: ResolveEscalationRequest,
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    clinic_id = UUID(user["clinic_id"])
    res = await db.execute(
        select(Escalation).where(Escalation.id == escalation_id, Escalation.clinic_id == clinic_id)
    )
    esc = res.scalar_one_or_none()
    if not esc:
        raise HTTPException(status_code=404, detail="Эскалация не найдена")

    esc.is_resolved = True
    esc.resolution_type = payload.resolution_type
    esc.doctor_note = payload.doctor_note
    esc.resolved_by = UUID(user["sub"])
    esc.resolved_at = datetime.now(timezone.utc)

    db.add(
        AuditLog(
            actor_id=UUID(user["sub"]),
            actor_role=user["role"],
            action="RESOLVE_ESCALATION",
            target_patient_id=esc.patient_id,
        )
    )
    await db.commit()
    return {"id": str(esc.id), "is_resolved": True, "resolved_at": esc.resolved_at.isoformat()}


@app.get("/api/v1/doctor/stream/alerts")
async def stream_clinic_alerts(user: dict = Depends(require_role(["doctor", "clinic_admin"]))):
    clinic_id = user["clinic_id"]
    channel = f"pubsub:clinic:{clinic_id}:alerts"

    async def event_generator():
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(channel)
        try:
            while True:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if msg and msg["type"] == "message":
                    yield {"event": "escalation_created", "data": msg["data"]}
                else:
                    yield {"event": "ping", "data": json.dumps({"status": "alive"})}
                await asyncio.sleep(0.2)
        finally:
            await pubsub.unsubscribe(channel)

    return EventSourceResponse(event_generator())



# --- EXTENDED CLINICAL & GPT HEALTH ENDPOINTS ---
from pydantic import BaseModel as _ExtBaseModel

class PatientCreateRequest(_ExtBaseModel):
    full_name: str
    birth_date: date
    gender: str = "male"
    phone: str
    target_sys: int = 130
    target_dia: int = 80
    alert_sys_threshold: int = 160
    alert_dia_threshold: int = 100
    drug_morning: str = "Периндоприл 5 мг"
    drug_evening: str = "Амлодипин 5 мг"

class DoctorAiConsultRequest(_ExtBaseModel):
    prompt: str
    patient_id: UUID | None = None

@app.get("/api/v1/doctor/cohort")
async def get_doctor_cohort(
    search: str | None = Query(None),
    status: str | None = Query(None),
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    clinic_id = UUID(user["clinic_id"])
    rows = await db.execute(
        select(ClinicalProfile, PatientIdentity)
        .join(PatientIdentity, ClinicalProfile.patient_id == PatientIdentity.patient_id)
        .where(ClinicalProfile.clinic_id == clinic_id)
        .order_by(PatientIdentity.full_name.asc())
    )
    fourteen_days_ago = datetime.now(timezone.utc) - timedelta(days=14)
    cohort = []
    for profile, ident in rows.all():
        if search and search.lower() not in ident.full_name.lower() and search not in ident.phone:
            continue
        esc_res = await db.execute(
            select(Escalation).where(Escalation.patient_id == profile.patient_id, Escalation.is_resolved == False)
        )
        active_escs = esc_res.scalars().all()
        pat_sev = "red" if any(e.severity == "red" for e in active_escs) else ("yellow" if any(e.severity == "yellow" for e in active_escs) else "green")
        if status and status != "all" and pat_sev != status:
            continue

        bp_res = await db.execute(
            select(BpReading)
            .where(BpReading.patient_id == profile.patient_id, BpReading.measured_at >= fourteen_days_ago)
            .order_by(desc(BpReading.measured_at))
        )
        bps = bp_res.scalars().all()
        last_bp = bps[0] if bps else None
        avg_sys = round(sum(b.systolic for b in bps) / len(bps)) if bps else None
        avg_dia = round(sum(b.diastolic for b in bps) / len(bps)) if bps else None

        meds_res = await db.execute(select(Medication).where(Medication.patient_id == profile.patient_id, Medication.is_active == True))
        meds = [f"{m.drug_name} {m.dosage}" for m in meds_res.scalars().all()]

        cohort.append({
            "patient_id": str(profile.patient_id),
            "full_name": ident.full_name,
            "age": date.today().year - ident.birth_date.year,
            "gender": ident.gender,
            "phone": ident.phone,
            "invite_code": ident.invite_code,
            "severity": pat_sev,
            "monitoring_status": profile.monitoring_status,
            "target_bp": f"{profile.target_sys}/{profile.target_dia}",
            "last_bp": f"{last_bp.systolic}/{last_bp.diastolic}" if last_bp else "—",
            "avg_bp_14d": f"{avg_sys}/{avg_dia}" if avg_sys else "—",
            "completion_pct_14d": min(100, round((len(bps) / 28) * 100)),
            "medications": meds,
            "active_alerts_count": len(active_escs),
        })
    return {"total": len(cohort), "patients": cohort}

@app.post("/api/v1/doctor/patients", status_code=201)
async def create_cohort_patient(
    payload: PatientCreateRequest,
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    import random
    clinic_id = UUID(user["clinic_id"])
    doctor_id = UUID(user["sub"])
    invite_code = f"CF-2026-{random.randint(1000, 9999)}"
    ident = PatientIdentity(
        full_name=payload.full_name.strip(),
        birth_date=payload.birth_date,
        gender=payload.gender,
        phone=payload.phone.strip(),
        invite_code=invite_code,
        consent_signed_at=datetime.now(timezone.utc),
    )
    db.add(ident)
    await db.flush()

    profile = ClinicalProfile(
        patient_id=ident.patient_id,
        clinic_id=clinic_id,
        doctor_id=doctor_id,
        target_sys=payload.target_sys,
        target_dia=payload.target_dia,
        alert_sys_threshold=payload.alert_sys_threshold,
        alert_dia_threshold=payload.alert_dia_threshold,
    )
    db.add(profile)

    if payload.drug_morning.strip():
        parts = payload.drug_morning.strip().rsplit(" ", 1)
        db.add(Medication(patient_id=ident.patient_id, drug_name=parts[0], dosage=parts[1] if len(parts) > 1 else "5 мг", schedule_period="morning"))
    if payload.drug_evening.strip():
        parts = payload.drug_evening.strip().rsplit(" ", 1)
        db.add(Medication(patient_id=ident.patient_id, drug_name=parts[0], dosage=parts[1] if len(parts) > 1 else "5 мг", schedule_period="evening"))

    await db.commit()
    return {"patient_id": str(ident.patient_id), "full_name": ident.full_name, "invite_code": invite_code}

@app.get("/api/v1/doctor/analytics")
async def get_clinic_analytics(
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    clinic_id = UUID(user["clinic_id"])
    rows = await db.execute(
        select(ClinicalProfile, PatientIdentity)
        .join(PatientIdentity, ClinicalProfile.patient_id == PatientIdentity.patient_id)
        .where(ClinicalProfile.clinic_id == clinic_id)
    )
    patients = rows.all()
    fourteen_days_ago = datetime.now(timezone.utc) - timedelta(days=14)

    total_readings = 0
    in_target_readings = 0
    daily_map: dict[str, dict] = {}
    patient_bars = []

    for profile, ident in patients:
        bp_res = await db.execute(
            select(BpReading)
            .where(BpReading.patient_id == profile.patient_id, BpReading.measured_at >= fourteen_days_ago)
            .order_by(BpReading.measured_at.asc())
        )
        bps = bp_res.scalars().all()
        total_readings += len(bps)
        in_target_readings += sum(1 for b in bps if not b.is_above_target)

        avg_sys = round(sum(b.systolic for b in bps) / len(bps)) if bps else 0
        avg_dia = round(sum(b.diastolic for b in bps) / len(bps)) if bps else 0
        patient_bars.append({
            "name": ident.full_name.split()[0],
            "avg_sys": avg_sys,
            "avg_dia": avg_dia,
            "target_sys": profile.target_sys,
            "adherence_pct": min(100, round((len(bps) / 28) * 100)),
        })

        for b in bps:
            d_key = b.measured_at.strftime("%m-%d")
            bucket = daily_map.setdefault(d_key, {"date": d_key, "sys_sum": 0, "dia_sum": 0, "count": 0, "alerts": 0})
            bucket["sys_sum"] += b.systolic
            bucket["dia_sum"] += b.diastolic
            bucket["count"] += 1
            if b.is_alert_trigger:
                bucket["alerts"] += 1

    trend_series = [
        {
            "date": k,
            "avg_sys": round(v["sys_sum"] / v["count"]),
            "avg_dia": round(v["dia_sum"] / v["count"]),
            "alerts": v["alerts"],
        }
        for k, v in sorted(daily_map.items())
    ]

    esc_res = await db.execute(
        select(Escalation, PatientIdentity)
        .join(PatientIdentity, Escalation.patient_id == PatientIdentity.patient_id)
        .where(Escalation.clinic_id == clinic_id)
        .order_by(desc(Escalation.created_at))
        .limit(20)
    )
    escalations_history = [
        {
            "id": str(e.id),
            "patient_id": str(e.patient_id),
            "patient_name": ident.full_name,
            "severity": e.severity,
            "trigger_rule": e.trigger_rule,
            "description": e.description,
            "is_resolved": e.is_resolved,
            "resolution_type": e.resolution_type,
            "doctor_note": e.doctor_note,
            "created_at": e.created_at.isoformat(),
        }
        for e, ident in esc_res.all()
    ]

    return {
        "kpi": {
            "total_patients": len(patients),
            "target_control_pct": round((in_target_readings / total_readings) * 100) if total_readings else 0,
            "total_readings_14d": total_readings,
            "unresolved_alerts": sum(1 for e in escalations_history if not e["is_resolved"]),
        },
        "trend_series": trend_series,
        "patient_bars": patient_bars,
        "escalations_history": escalations_history,
    }

@app.post("/api/v1/doctor/ai/consult")
async def doctor_ai_consult(
    payload: DoctorAiConsultRequest,
    user: dict = Depends(require_role(["doctor", "clinic_admin"])),
    db: AsyncSession = Depends(get_db),
):
    clinic_id = UUID(user["clinic_id"])
    prompt_lower = payload.prompt.lower()

    # If specific patient selected, generate structured clinical summary via integrated AI engine
    if payload.patient_id:
        row = await db.execute(
            select(ClinicalProfile, PatientIdentity)
            .join(PatientIdentity, ClinicalProfile.patient_id == PatientIdentity.patient_id)
            .where(ClinicalProfile.patient_id == payload.patient_id, ClinicalProfile.clinic_id == clinic_id)
        )
        pair = row.first()
        if pair:
            profile, ident = pair
            since = datetime.now(timezone.utc) - timedelta(days=14)
            bp_res = await db.execute(
                select(BpReading).where(BpReading.patient_id == profile.patient_id, BpReading.measured_at >= since)
            )
            bps = bp_res.scalars().all()
            m_bps = [b for b in bps if b.period == "morning"]
            e_bps = [b for b in bps if b.period == "evening"]
            missed_res = await db.execute(
                select(func.count(AdherenceLog.id)).where(
                    AdherenceLog.patient_id == profile.patient_id,
                    AdherenceLog.status == "missed",
                    AdherenceLog.scheduled_date >= date.today() - timedelta(days=14),
                )
            )
            metrics = {
                "period_days": 14,
                "measurement_completion_pct": min(100, round((len(bps) / 28) * 100)),
                "missed_doses_count": missed_res.scalar() or 0,
                "avg_morning_bp": f"{round(sum(b.systolic for b in m_bps)/len(m_bps))}/{round(sum(b.diastolic for b in m_bps)/len(m_bps))}" if m_bps else "—",
                "avg_evening_bp": f"{round(sum(b.systolic for b in e_bps)/len(e_bps))}/{round(sum(b.diastolic for b in e_bps)/len(e_bps))}" if e_bps else "—",
                "alert_threshold_hits": sum(1 for b in bps if b.is_alert_trigger),
            }
            bullets = ai_agent_adapter.build_doctor_highlights(metrics)
            answer = (
                f"**Клинический разбор: {ident.full_name}** (целевой коридор {profile.target_sys}/{profile.target_dia} мм рт. ст.):\n\n"
                + "\n".join(f"• {b}" for b in bullets)
                + "\n\n*Примечание: сводка сформирована верифицированным модулем DoctorSummary на основе телеметрии за 14 дней.*"
            )
            return {"answer": answer, "mode": "patient_summary", "patient_name": ident.full_name}

    # Cohort-wide clinical reasoning
    rows = await db.execute(
        select(ClinicalProfile, PatientIdentity)
        .join(PatientIdentity, ClinicalProfile.patient_id == PatientIdentity.patient_id)
        .where(ClinicalProfile.clinic_id == clinic_id)
    )
    patients = rows.all()
    esc_res = await db.execute(
        select(Escalation, PatientIdentity)
        .join(PatientIdentity, Escalation.patient_id == PatientIdentity.patient_id)
        .where(Escalation.clinic_id == clinic_id, Escalation.is_resolved == False)
    )
    active_escs = esc_res.all()

    if "красн" in prompt_lower or "срочн" in prompt_lower or "риск" in prompt_lower or "тревог" in prompt_lower:
        if not active_escs:
            answer = "В настоящий момент в вашей клинике нет необработанных красных или жёлтых эскалаций. Все активные пациенты находятся под плановым наблюдением."
        else:
            lines = [f"• **{ident.full_name}** [{e.severity.upper()} / {e.trigger_rule}]: {e.description}" for e, ident in active_escs]
            answer = f"Обнаружено активных сигналов триажа: **{len(active_escs)}** из {len(patients)} пациентов когорты:\n\n" + "\n".join(lines)
    else:
        lines = [f"• **{ident.full_name}** — цель {prof.target_sys}/{prof.target_dia}, порог тревоги {prof.alert_sys_threshold}/{prof.alert_dia_threshold}" for prof, ident in patients]
        answer = (
            f"Под наблюдением в клинике находится **{len(patients)} пациентов**, открытых эскалаций: **{len(active_escs)}**.\n\n"
            + "\n".join(lines)
            + "\n\nВыберите конкретного пациента в селекторе выше, чтобы получить 14-дневную сводку `DoctorSummary`, или спросите про риски и пропуски терапии."
        )
    return {"answer": answer, "mode": "cohort_copilot", "patient_name": None}


# --- INTERNAL AI ENGINE ROUTES (CardioFlow-AI) ---
try:
    from cardioflow.adherence_api import router as internal_adherence_router
    from cardioflow.pressure_api import router as internal_pressure_router
    from cardioflow.adherence_alert_api import router as internal_alert_router
    from cardioflow.doctor_summary import SummaryMetrics, render_summary

    app.include_router(internal_adherence_router, tags=["Internal AI - Adherence"])
    app.include_router(internal_pressure_router, tags=["Internal AI - Pressure Rules"])
    app.include_router(internal_alert_router, tags=["Internal AI - Escalations"])

    @app.post("/internal/v1/doctor-summaries", tags=["Internal AI - Summary"])
    async def internal_doctor_summary(metrics: SummaryMetrics):
        summary = render_summary(metrics)
        return {"bullets": summary.bullets, "mode": "template"}
except Exception as _ai_import_err:
    import logging
    logging.getLogger(__name__).warning("Internal AI routers skipped: %s", _ai_import_err)
