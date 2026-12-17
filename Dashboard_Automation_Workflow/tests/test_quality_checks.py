import pandas as pd

from src.quality_checks import run_quality_checks


def _valid_frames():
    customers = pd.DataFrame({
        "customer_id": ["C1"],
        "signup_date": pd.to_datetime(["2026-01-01"]),
    })
    rentals = pd.DataFrame({
        "rental_id": ["R1"],
        "customer_id": ["C1"],
        "start_date": pd.to_datetime(["2026-01-02"]),
        "end_date": pd.to_datetime(["2026-01-31"]),
        "monthly_rent": [1000.0],
        "status": ["closed"],
    })
    payments = pd.DataFrame({
        "payment_id": ["P1"],
        "rental_id": ["R1"],
        "payment_date": pd.to_datetime(["2026-01-05"]),
        "amount": [1000.0],
        "status": ["success"],
    })
    return customers, rentals, payments


def _check(report, check_id):
    return next(item for item in report["checks"] if item["check_id"] == check_id)


def test_valid_data_passes_release_gate():
    report = run_quality_checks(*_valid_frames())
    assert report["release_allowed"] is True
    assert report["summary"]["critical_failures"] == 0


def test_empty_source_blocks_release():
    customers, rentals, payments = _valid_frames()
    report = run_quality_checks(customers.iloc[0:0], rentals, payments)
    assert report["release_allowed"] is False
    assert _check(report, "customers_not_empty")["status"] == "failed"


def test_duplicate_primary_key_blocks_release():
    customers, rentals, payments = _valid_frames()
    customers = pd.concat([customers, customers], ignore_index=True)
    report = run_quality_checks(customers, rentals, payments)
    assert report["release_allowed"] is False
    assert _check(report, "customers_primary_key")["status"] == "failed"


def test_orphan_payment_blocks_release():
    customers, rentals, payments = _valid_frames()
    payments.loc[0, "rental_id"] = "UNKNOWN"
    report = run_quality_checks(customers, rentals, payments)
    assert report["release_allowed"] is False
    assert _check(report, "payments_rental_relationship")["status"] == "failed"


def test_nonpositive_payment_blocks_release():
    customers, rentals, payments = _valid_frames()
    payments.loc[0, "amount"] = 0
    report = run_quality_checks(customers, rentals, payments)
    assert report["release_allowed"] is False
    assert _check(report, "payment_amounts_positive")["status"] == "failed"


def test_payment_after_end_date_is_warning_not_blocker():
    customers, rentals, payments = _valid_frames()
    payments.loc[0, "payment_date"] = pd.Timestamp("2026-02-02")
    report = run_quality_checks(customers, rentals, payments)
    assert report["release_allowed"] is True
    assert _check(report, "payments_after_rental_end")["status"] == "warning"


def test_missing_schema_blocks_release_without_crashing():
    customers, rentals, payments = _valid_frames()
    payments = payments.drop(columns=["amount"])
    report = run_quality_checks(customers, rentals, payments)
    assert report["release_allowed"] is False
    assert _check(report, "payments_schema")["status"] == "failed"


def test_report_is_json_serializable():
    import json

    report = run_quality_checks(*_valid_frames())
    json.dumps(report)
