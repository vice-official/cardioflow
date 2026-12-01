from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

_AI_SRC = Path(__file__).resolve().parents[2] / "ai_engine" / "src"
if _AI_SRC.exists() and str(_AI_SRC) not in sys.path:
    sys.path.insert(0, str(_AI_SRC))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.events import publish_clinic_alert
from app.models import BpReading, ClinicalProfile, Escalation

from cardioflow.pressure_rules import PressurePolicy, PressureReading, TrendResult, evaluate_pressure


async def evaluate_bp_rules(
    db: AsyncSession,
    profile: ClinicalProfile,
    systolic: int,
    diastolic: int,
) -> tuple[bool, str]:
    escalation_triggered = False
    feedback = "Показатели в пределах вашего целевого коридора."

    if systolic > profile.target_sys or diastolic > profile.target_dia:
        feedback = "Показатели немного выше целевого коридора. Продолжайте плановый контроль."

    now = datetime.now(timezone.utc)
    ten_days_ago = now - timedelta(days=10)
    five_days_ago = now - timedelta(days=5)

    res = await db.execute(
        select(BpReading)
        .where(BpReading.patient_id == profile.patient_id, BpReading.measured_at >= ten_days_ago)
        .order_by(BpReading.measured_at.asc())
    )
    readings = res.scalars().all()
    prev_window = [r.systolic for r in readings if r.measured_at < five_days_ago]
    baseline_sys = (sum(prev_window) / len(prev_window)) if prev_window else float(profile.target_sys)

    # Строго возрастающие временные метки для детерминированного движка pressure_rules
    pr_list: list[PressureReading] = []
    last_ts: datetime | None = None
    for r in readings[-10:]:
        ts = r.measured_at if r.measured_at.tzinfo else r.measured_at.replace(tzinfo=timezone.utc)
        if last_ts is not None and ts <= last_ts:
            ts = last_ts + timedelta(seconds=1)
        last_ts = ts
        pr_list.append(PressureReading(measured_at=ts, systolic=float(r.systolic), diastolic=float(r.diastolic)))

    if not pr_list:
        pr_list.append(PressureReading(measured_at=now, systolic=float(systolic), diastolic=float(diastolic)))

    policy = PressurePolicy(
        systolic_threshold=float(profile.alert_sys_threshold),
        diastolic_threshold=float(profile.alert_dia_threshold),
        threshold_mode="either",
        sustained_increase=10.0,
        consecutive_readings=3,
        trend_window=timedelta(days=5),
    )
    decision = evaluate_pressure(pr_list, baseline_systolic=baseline_sys, policy=policy)

    if decision.absolute_threshold_reached:
        desc = (
            f"Зафиксировано превышение порога АД: {systolic}/{diastolic} мм рт. ст. "
            f"(порог пациента {profile.alert_sys_threshold}/{profile.alert_dia_threshold})."
        )
        esc = Escalation(
            patient_id=profile.patient_id,
            clinic_id=profile.clinic_id,
            severity="red",
            trigger_rule="ACUTE_HIGH_BP",
            description=desc,
        )
        db.add(esc)
        await db.flush()
        escalation_triggered = True
        feedback = (
            "Показатели существенно отклоняются от целевого коридора. "
            "Уведомление автоматически передано вашему лечащему врачу. Рекомендуем связаться с клиникой."
        )
        await publish_clinic_alert(
            str(profile.clinic_id),
            {
                "escalation_id": str(esc.id),
                "patient_id": str(profile.patient_id),
                "severity": "red",
                "trigger_rule": "ACUTE_HIGH_BP",
                "description": desc,
            },
        )
        return escalation_triggered, feedback

    if decision.systolic_trend == TrendResult.TRIGGERED:
        desc = (
            f"Выявлен устойчивый рост систолического АД (+10 мм рт. ст. относительно базового уровня "
            f"{round(baseline_sys)} мм рт. ст. в 3 последовательных замерах)."
        )
        esc = Escalation(
            patient_id=profile.patient_id,
            clinic_id=profile.clinic_id,
            severity="yellow",
            trigger_rule="UPWARD_TREND_10MMHG",
            description=desc,
        )
        db.add(esc)
        await db.flush()
        escalation_triggered = True
        await publish_clinic_alert(
            str(profile.clinic_id),
            {
                "escalation_id": str(esc.id),
                "patient_id": str(profile.patient_id),
                "severity": "yellow",
                "trigger_rule": "UPWARD_TREND_10MMHG",
                "description": desc,
            },
        )

    return escalation_triggered, feedback
