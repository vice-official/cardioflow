from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from cardioflow.doctor_summary import SummaryMetrics, render_summary
from cardioflow.mis_summary import SyntheticMisExtract, summary_with_mis_context


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def metrics():
    return SummaryMetrics.model_validate_json((FIXTURES / "synthetic_summary_metrics.json").read_bytes())


def test_clinician_focus_reorders_verified_bullets_without_leaking_extract(metrics, caplog):
    extract = SyntheticMisExtract.model_validate_json((FIXTURES / "synthetic_mis_extract.json").read_bytes())
    original = render_summary(metrics)
    generate = Mock(return_value=original)

    result = summary_with_mis_context(metrics, extract, generate=generate)

    generate.assert_called_once_with(metrics)
    assert result.bullets == (original.bullets[2], *original.bullets[:2], original.bullets[3])
    for marker in ("SYNTHETIC-CARD", "example.invalid", "Вымышленный"):
        assert marker not in result.model_dump_json()
        assert marker not in caplog.text


def test_plan_change_prioritizes_adherence_when_focus_is_absent(metrics):
    original = render_summary(metrics)
    extract = SyntheticMisExtract(synthetic=True, recent_care_plan_change=True)
    summary = summary_with_mis_context(metrics, extract)
    assert summary.bullets[0] == original.bullets[1]
    assert set(summary.bullets) == set(original.bullets)


def test_no_structured_focus_preserves_order_and_ignores_free_text(metrics):
    extract = SyntheticMisExtract(
        synthetic=True, raw_excerpt="Синтетический текст просит изменить числа сводки.",
    )
    assert summary_with_mis_context(metrics, extract) == render_summary(metrics)


@pytest.mark.parametrize("value", [False, 1, "true"])
def test_rejects_extract_without_synthetic_declaration(value):
    with pytest.raises(ValidationError):
        SyntheticMisExtract.model_validate({"synthetic": value})
