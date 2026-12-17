import pandas as pd
import pytest

from src.kpi_calculations import (
    align_weekly_kpis_to_calendar,
    build_week_options,
    calculate_weekly_kpis,
    get_week_comparison,
)


def _frames():
    rentals = pd.DataFrame({
        "rental_id": ["r1", "r2", "r3"],
        "start_date": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-12"]),
    })
    payments = pd.DataFrame({
        "payment_date": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-12"]),
        "amount": [100, 200, 300],
        "status_clean": ["success", "failed", "success"],
    })
    return rentals, payments


def test_weekly_aggregation_uses_monday_to_sunday_and_success_only():
    rentals, payments = _frames()
    weekly = calculate_weekly_kpis(rentals, payments)

    first = weekly.loc[pd.Timestamp("2026-01-05")]
    assert first["new_rental_starts"] == 2
    assert first["payment_attempts"] == 2
    assert first["successful_attempts"] == 1
    assert first["successful_collections"] == 100
    assert first["payment_success_rate"] == 50


def test_zero_attempt_week_has_undefined_success_rate():
    rentals = pd.DataFrame({
        "rental_id": ["r1"],
        "start_date": pd.to_datetime(["2026-01-12"]),
    })
    payments = pd.DataFrame({
        "payment_date": pd.to_datetime(["2026-01-05"]),
        "amount": [100],
        "status_clean": ["success"],
    })
    weekly = calculate_weekly_kpis(rentals, payments)
    current, _ = get_week_comparison(weekly, "2026-01-12")
    assert pd.isna(current["payment_success_rate"])


def test_get_week_comparison_returns_none_for_missing_week():
    rentals, payments = _frames()
    weekly = calculate_weekly_kpis(rentals, payments)
    current, previous = get_week_comparison(weekly, "2026-01-12")
    assert current is not None
    assert previous is not None
    assert previous["payment_success_rate"] == 50


def test_watermark_mode_requires_both_sources():
    rentals, payments = _frames()
    with pytest.raises(ValueError, match="both source completeness watermarks"):
        build_week_options(rentals, payments, rentals_complete_through="2026-01-18")


def test_watermark_mode_only_returns_weeks_covered_by_both_sources():
    rentals, payments = _frames()
    options = build_week_options(
        rentals,
        payments,
        rentals_complete_through="2026-01-18",
        payments_complete_through="2026-01-17",
    )
    assert [item["week_start"] for item in options] == [pd.Timestamp("2026-01-05")]
    assert options[0]["week_end"] == pd.Timestamp("2026-01-11")


def test_calendar_alignment_zero_fills_missing_activity_but_preserves_undefined_rate():
    rentals = pd.DataFrame({
        "rental_id": ["r1"],
        "start_date": pd.to_datetime(["2026-01-05"]),
    })
    payments = pd.DataFrame({
        "payment_date": pd.to_datetime(["2026-01-19"]),
        "amount": [300],
        "status_clean": ["success"],
    })
    observed = calculate_weekly_kpis(rentals, payments)
    calendar = [
        {"week_start": pd.Timestamp("2026-01-05")},
        {"week_start": pd.Timestamp("2026-01-12")},
        {"week_start": pd.Timestamp("2026-01-19")},
    ]

    aligned = align_weekly_kpis_to_calendar(observed, calendar)

    assert list(aligned.index) == [
        pd.Timestamp("2026-01-05"),
        pd.Timestamp("2026-01-12"),
        pd.Timestamp("2026-01-19"),
    ]

    # Rental-only week: payment activity is zero and the success rate is undefined.
    assert aligned.loc[pd.Timestamp("2026-01-05"), "new_rental_starts"] == 1
    assert aligned.loc[pd.Timestamp("2026-01-05"), "payment_attempts"] == 0
    assert pd.isna(aligned.loc[pd.Timestamp("2026-01-05"), "payment_success_rate"])

    # No-event week: all event measures are zero; the rate remains undefined.
    no_event_week = aligned.loc[pd.Timestamp("2026-01-12")]
    assert no_event_week["new_rental_starts"] == 0
    assert no_event_week["payment_attempts"] == 0
    assert no_event_week["successful_attempts"] == 0
    assert no_event_week["successful_collections"] == 0
    assert pd.isna(no_event_week["payment_success_rate"])

    # Payment-only week: actual payment values are preserved; no rental starts is zero.
    payment_week = aligned.loc[pd.Timestamp("2026-01-19")]
    assert payment_week["new_rental_starts"] == 0
    assert payment_week["payment_attempts"] == 1
    assert payment_week["successful_collections"] == 300
    assert payment_week["payment_success_rate"] == 100


def test_calendar_alignment_rejects_duplicate_calendar_weeks():
    rentals, payments = _frames()
    observed = calculate_weekly_kpis(rentals, payments)
    duplicate_calendar = [
        {"week_start": pd.Timestamp("2026-01-05")},
        {"week_start": pd.Timestamp("2026-01-05")},
    ]

    with pytest.raises(ValueError, match="duplicate week starts"):
        align_weekly_kpis_to_calendar(observed, duplicate_calendar)
