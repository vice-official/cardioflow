import random
import uuid
from datetime import date, datetime, time, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.security import get_password_hash
from app.models import (
    AdherenceLog,
    BpReading,
    Clinic,
    ClinicalProfile,
    Doctor,
    Escalation,
    Medication,
    PatientIdentity,
)


async def seed_demo_data(db: AsyncSession):
    existing = await db.execute(select(Clinic).limit(1))
    if existing.scalar_one_or_none():
        return

    clinic = Clinic(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        name="Центр кардиологии и превентивной медицины №1",
        region_code="77",
        ehr_system_type="fhir_r4",
    )
    db.add(clinic)
    await db.flush()

    doctor = Doctor(
        id=uuid.UUID("22222222-2222-2222-2222-222222222222"),
        clinic_id=clinic.id,
        full_name="Соколова Елена Викторовна",
        email="doctor@cardioflow.ru",
        password_hash=get_password_hash("doctor123"),
        role="doctor",
    )
    db.add(doctor)
    await db.flush()

    patients_spec = [
        {
            "id": uuid.UUID("33333333-3333-3333-3333-333333333301"),
            "name": "Смирнов Александр Николаевич",
            "birth": date(1964, 5, 14),
            "gender": "male",
            "phone": "+79991234567",
            "invite": "CF-2026-DEMO",
            "target_sys": 130,
            "target_dia": 80,
            "pattern": "red_spike",
        },
        {
            "id": uuid.UUID("33333333-3333-3333-3333-333333333302"),
            "name": "Ковалева Надежда Петровна",
            "birth": date(1958, 11, 2),
            "gender": "female",
            "phone": "+79992345678",
            "invite": "CF-2026-002",
            "target_sys": 135,
            "target_dia": 85,
            "pattern": "yellow_trend",
        },
        {
            "id": uuid.UUID("33333333-3333-3333-3333-333333333303"),
            "name": "Морозов Виктор Сергеевич",
            "birth": date(1971, 8, 23),
            "gender": "male",
            "phone": "+79993456789",
            "invite": "CF-2026-003",
            "target_sys": 125,
            "target_dia": 80,
            "pattern": "stable",
        },
        {
            "id": uuid.UUID("33333333-3333-3333-3333-333333333304"),
            "name": "Белова Татьяна Ивановна",
            "birth": date(1961, 2, 19),
            "gender": "female",
            "phone": "+79994567890",
            "invite": "CF-2026-004",
            "target_sys": 130,
            "target_dia": 80,
            "pattern": "stable",
        },
    ]

    now = datetime.now(timezone.utc)
    rng = random.Random(42)

    for p in patients_spec:
        ident = PatientIdentity(
            patient_id=p["id"],
            full_name=p["name"],
            birth_date=p["birth"],
            gender=p["gender"],
            phone=p["phone"],
            invite_code=p["invite"],
            consent_signed_at=now - timedelta(days=15),
        )
        db.add(ident)
        await db.flush()

        profile = ClinicalProfile(
            patient_id=p["id"],
            clinic_id=clinic.id,
            doctor_id=doctor.id,
            target_sys=p["target_sys"],
            target_dia=p["target_dia"],
            alert_sys_threshold=160,
            alert_dia_threshold=100,
        )
        db.add(profile)
        await db.flush()

        med1 = Medication(
            patient_id=p["id"],
            drug_name="Периндоприл",
            dosage="5 мг",
            schedule_period="morning",
        )
        med2 = Medication(
            patient_id=p["id"],
            drug_name="Амлодипин",
            dosage="5 мг",
            schedule_period="evening",
        )
        db.add_all([med1, med2])
        await db.flush()

        for day_offset in range(13, -1, -1):
            day_dt = now - timedelta(days=day_offset)
            for period, hour in [("morning", 8), ("evening", 20)]:
                if day_offset == 0 and period == "evening":
                    continue
                measured = day_dt.replace(hour=hour, minute=rng.randint(5, 45), second=0, microsecond=0)
                if p["pattern"] == "red_spike":
                    sys_val = rng.randint(128, 138) if day_offset > 1 else (168 if period == "morning" else 174)
                    dia_val = rng.randint(78, 86) if day_offset > 1 else (102 if period == "morning" else 106)
                elif p["pattern"] == "yellow_trend":
                    base_add = 0 if day_offset > 6 else 13
                    sys_val = rng.randint(126, 134) + base_add
                    dia_val = rng.randint(78, 84) + (6 if day_offset <= 6 else 0)
                else:
                    sys_val = rng.randint(118, 129)
                    dia_val = rng.randint(74, 82)

                db.add(
                    BpReading(
                        measured_at=measured,
                        patient_id=p["id"],
                        systolic=sys_val,
                        diastolic=dia_val,
                        pulse=rng.randint(64, 78),
                        period=period,
                        source="manual",
                        is_above_target=sys_val > p["target_sys"] or dia_val > p["target_dia"],
                        is_alert_trigger=sys_val >= 160 or dia_val >= 100,
                    )
                )

                if day_offset > 0:
                    med = med1 if period == "morning" else med2
                    missed = (p["pattern"] in ["red_spike", "yellow_trend"] and day_offset in [2, 5] and period == "evening")
                    db.add(
                        AdherenceLog(
                            patient_id=p["id"],
                            medication_id=med.id,
                            scheduled_date=measured.date(),
                            period=period,
                            status="missed" if missed else "taken",
                            skip_reason_tag="side_effect" if (missed and p["pattern"] == "red_spike") else ("forgot" if missed else None),
                            patient_comment="Легкое головокружение вечером, решил пропустить" if (missed and p["pattern"] == "red_spike") else None,
                        )
                    )

        if p["pattern"] == "red_spike":
            db.add(
                Escalation(
                    patient_id=p["id"],
                    clinic_id=clinic.id,
                    severity="red",
                    trigger_rule="ACUTE_HIGH_BP",
                    description="Зафиксировано повышение АД до 174/106 мм рт. ст. и жалоба на головокружение при вечернем приеме.",
                    is_resolved=False,
                )
            )
        elif p["pattern"] == "yellow_trend":
            db.add(
                Escalation(
                    patient_id=p["id"],
                    clinic_id=clinic.id,
                    severity="yellow",
                    trigger_rule="UPWARD_TREND_10MMHG",
                    description="Устойчивый рост среднего систолического АД на +13 мм рт. ст. за последние 5 дней.",
                    is_resolved=False,
                )
            )

    await db.commit()
