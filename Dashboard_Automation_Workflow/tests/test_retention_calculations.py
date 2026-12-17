from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data_loader import load_data
from src.retention_calculations import calculate_retention, _last_complete_month


PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def source_frames():
    return load_data(PROJECT_ROOT / "data")


def test_retention_reconciles_on_assignment_data(source_frames):
    customers, rentals, payments = source_frames
    result = calculate_retention(
        customers, rentals, payments,
        payments_complete_through="2026-11-15",
    )

    assert result["last_complete_month"] == "2026-10"
    assert result["qa"]["release_allowed"] is True
    assert result["qa"]["summary"] == {"checks": 7, "passed": 7, "failed": 0}

    m3 = result["pooled"].set_index("metric").loc["M3"]
    assert m3["retained_customers"] == 227
    assert m3["eligible_customers"] == 398
    assert m3["retention_pct"] == pytest.approx(57.0351758794)

    organic = result["channel"].set_index("channel").loc["Organic"]
    pune = result["city"].set_index("city").loc["Pune"]
    study_table = result["first_rented_category"].set_index(
        "first_rented_category"
    ).loc["Study Table"]
    assert organic["retention"] == pytest.approx(61.7647058824)
    assert pune["retention"] == pytest.approx(67.2413793103)
    assert study_table["retention"] == pytest.approx(38.2352941176)


def test_watermark_controls_month_maturity(source_frames):
    customers, rentals, payments = source_frames
    mid_month = calculate_retention(
        customers, rentals, payments,
        payments_complete_through="2026-11-15",
    )
    month_end = calculate_retention(
        customers, rentals, payments,
        payments_complete_through="2026-11-30",
    )
    assert mid_month["last_complete_month"] == "2026-10"
    assert month_end["last_complete_month"] == "2026-11"
    assert mid_month["pooled"].set_index("metric").loc["M3", "eligible_customers"] == 398
    assert month_end["pooled"].set_index("metric").loc["M3", "eligible_customers"] == 459


def test_partial_month_is_not_mature():
    assert str(_last_complete_month("2026-11-15")) == "2026-10"
    assert str(_last_complete_month("2026-11-30")) == "2026-11"


def test_invalid_watermark_is_rejected(source_frames):
    customers, rentals, payments = source_frames
    with pytest.raises((ValueError, TypeError)):
        calculate_retention(
            customers, rentals, payments,
            payments_complete_through="not-a-date",
        )


def test_inputs_are_not_mutated(source_frames):
    customers, rentals, payments = source_frames
    snapshots = [frame.copy(deep=True) for frame in source_frames]
    calculate_retention(
        customers, rentals, payments,
        payments_complete_through="2026-11-15",
    )
    for actual, expected in zip(source_frames, snapshots):
        pd.testing.assert_frame_equal(actual, expected)
