"""Схемы HTTP без зависимостей серверного приложения."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from .doctor_summary import DoctorSummary


SUMMARY_DB_PATH = "/internal/v1/doctor-summaries/from-db"
SummaryMode = Literal["template", "openai"]


class SyntheticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    synthetic: Literal[True]

    @field_validator("synthetic", mode="before")
    @classmethod
    def require_json_true(cls, value: object) -> Literal[True]:
        if value is not True:
            raise ValueError("Требуются синтетические данные.")
        return True


class SummaryResponse(DoctorSummary):
    mode: SummaryMode
