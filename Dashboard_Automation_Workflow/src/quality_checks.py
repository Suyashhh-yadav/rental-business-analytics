"""Deterministic data-quality checks and publication release gate.

The checks in this module complement (rather than replace) the strict input
validation in ``data_loader``. Business exceptions are reported as warnings
so that they remain visible without being silently discarded.
"""

from __future__ import annotations

from typing import Any

import pandas as pd


_REQUIRED_COLUMNS = {
    "customers": {"customer_id", "signup_date"},
    "rentals": {
        "rental_id", "customer_id", "start_date", "end_date",
        "monthly_rent", "status",
    },
    "payments": {"payment_id", "rental_id", "payment_date", "amount", "status"},
}


def _result(
    check_id: str,
    severity: str,
    status: str,
    message: str,
    *,
    observed: Any = None,
) -> dict[str, Any]:
    item = {
        "check_id": check_id,
        "severity": severity,
        "status": status,
        "message": message,
    }
    if observed is not None:
        item["observed"] = observed
    return item


def _has_columns(frame: pd.DataFrame, required: set[str]) -> bool:
    return required.issubset(frame.columns)


def run_quality_checks(
    customers: pd.DataFrame,
    rentals: pd.DataFrame,
    payments: pd.DataFrame,
) -> dict[str, Any]:
    """Run QA checks and return a serializable report with a release decision.

    ``release_allowed`` is false only when at least one critical check fails.
    Warnings (such as payments after a rental end date) remain visible but do
    not automatically block publication.
    """
    frames = {
        "customers": customers,
        "rentals": rentals,
        "payments": payments,
    }
    checks: list[dict[str, Any]] = []

    # Schema and basic availability checks. Dependent checks are skipped safely
    # when required columns are absent, with the schema failure already recorded.
    schema_ok: dict[str, bool] = {}
    for name, frame in frames.items():
        missing = sorted(_REQUIRED_COLUMNS[name] - set(frame.columns))
        schema_ok[name] = not missing
        checks.append(_result(
            f"{name}_schema",
            "critical",
            "passed" if not missing else "failed",
            "Required columns are present." if not missing else f"Missing columns: {missing}",
            observed={"row_count": int(len(frame)), "missing_columns": missing},
        ))
        checks.append(_result(
            f"{name}_not_empty",
            "critical",
            "passed" if not frame.empty else "failed",
            "Source contains records." if not frame.empty else "Source contains no records.",
            observed=int(len(frame)),
        ))

    # Primary-key uniqueness and required key completeness.
    for name, frame, key in (
        ("customers", customers, "customer_id"),
        ("rentals", rentals, "rental_id"),
        ("payments", payments, "payment_id"),
    ):
        if key not in frame.columns:
            continue
        missing_count = int(frame[key].isna().sum())
        duplicate_count = int(frame[key].duplicated(keep=False).sum())
        passed = missing_count == 0 and duplicate_count == 0
        checks.append(_result(
            f"{name}_primary_key",
            "critical",
            "passed" if passed else "failed",
            "Primary key is complete and unique." if passed else
            "Primary key contains missing or duplicate values.",
            observed={"missing": missing_count, "duplicate_rows": duplicate_count},
        ))


    # Referential integrity.
    if {"customer_id"}.issubset(rentals.columns) and "customer_id" in customers.columns:
        orphan_count = int((~rentals["customer_id"].isin(customers["customer_id"])).sum())
        checks.append(_result(
            "rentals_customer_relationship",
            "critical",
            "passed" if orphan_count == 0 else "failed",
            "Every rental references a known customer." if orphan_count == 0 else
            "Some rentals reference unknown customers.",
            observed={"orphan_rentals": orphan_count},
        ))

    if "rental_id" in payments.columns and "rental_id" in rentals.columns:
        orphan_count = int((~payments["rental_id"].isin(rentals["rental_id"])).sum())
        checks.append(_result(
            "payments_rental_relationship",
            "critical",
            "passed" if orphan_count == 0 else "failed",
            "Every payment references a known rental." if orphan_count == 0 else
            "Some payments reference unknown rentals.",
            observed={"orphan_payments": orphan_count},
        ))

    # Numeric and date sanity checks.
    if "amount" in payments.columns:
        amount = pd.to_numeric(payments["amount"], errors="coerce")
        invalid_count = int((amount.isna() | amount.le(0)).sum())
        checks.append(_result(
            "payment_amounts_positive",
            "critical",
            "passed" if invalid_count == 0 else "failed",
            "Payment amounts are numeric and positive." if invalid_count == 0 else
            "Payment amounts contain missing, non-numeric or non-positive values.",
            observed={"invalid_rows": invalid_count},
        ))

    if "monthly_rent" in rentals.columns:
        rent = pd.to_numeric(rentals["monthly_rent"], errors="coerce")
        invalid_count = int((rent.isna() | rent.le(0)).sum())
        checks.append(_result(
            "monthly_rent_positive",
            "critical",
            "passed" if invalid_count == 0 else "failed",
            "Monthly rents are numeric and positive." if invalid_count == 0 else
            "Monthly rent contains missing, non-numeric or non-positive values.",
            observed={"invalid_rows": invalid_count},
        ))

    if {"start_date", "end_date"}.issubset(rentals.columns):
        start = pd.to_datetime(rentals["start_date"], errors="coerce")
        end = pd.to_datetime(rentals["end_date"], errors="coerce")
        invalid_count = int((start.isna() | (end.notna() & end.lt(start))).sum())
        checks.append(_result(
            "rental_date_order",
            "critical",
            "passed" if invalid_count == 0 else "failed",
            "Rental start/end dates are valid and ordered." if invalid_count == 0 else
            "Rental dates contain invalid starts or end dates before starts.",
            observed={"invalid_rows": invalid_count},
        ))

    # Known business exception: preserve and report, but do not block release.
    if {"rental_id", "end_date"}.issubset(rentals.columns) and \
            {"rental_id", "payment_date"}.issubset(payments.columns):
        rental_ends = rentals[["rental_id", "end_date"]].copy()
        rental_ends["end_date"] = pd.to_datetime(rental_ends["end_date"], errors="coerce")
        payment_dates = payments[["rental_id", "payment_date"]].copy()
        payment_dates["payment_date"] = pd.to_datetime(
            payment_dates["payment_date"], errors="coerce"
        )
        joined = payment_dates.merge(rental_ends, on="rental_id", how="left", validate="many_to_one")
        post_end_count = int((joined["end_date"].notna() &
                              joined["payment_date"].gt(joined["end_date"])).sum())
        checks.append(_result(
            "payments_after_rental_end",
            "warning",
            "passed" if post_end_count == 0 else "warning",
            "No payments occur after rental end dates." if post_end_count == 0 else
            "Payments after rental end dates require billing/closure reconciliation; records were retained.",
            observed={"payment_rows": post_end_count},
        ))

    # Informational source-size snapshot.
    checks.append(_result(
        "source_row_counts",
        "info",
        "passed",
        "Source row counts recorded for run traceability.",
        observed={name: int(len(frame)) for name, frame in frames.items()},
    ))

    counts = {
        severity: sum(1 for item in checks if item["severity"] == severity)
        for severity in ("critical", "warning", "info")
    }
    failures = sum(
        1 for item in checks
        if item["severity"] == "critical" and item["status"] == "failed"
    )
    report = {
        "report_version": 1,
        "release_allowed": failures == 0,
        "summary": {
            "total_checks": len(checks),
            "critical_checks": counts["critical"],
            "warning_checks": counts["warning"],
            "info_checks": counts["info"],
            "critical_failures": failures,
            "warnings": sum(1 for item in checks if item["status"] == "warning"),
        },
        "checks": checks,
    }
    return report
