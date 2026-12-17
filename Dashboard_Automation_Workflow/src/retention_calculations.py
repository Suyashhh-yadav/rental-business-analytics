"""Deterministic cohort retention calculations used by the analytics pipeline.

Business definition preserved from pages/2_Retention_Analysis.py:
- signup month defines the cohort;
- M1/M3/M6 refer to the corresponding calendar month after signup;
- retained means at least one successful payment in the target month;
- each customer counts at most once per target month;
- denominator is the original cohort, and immature cohort-months are null;
- segment retention is M3, split by channel, city and first rented category.

Unlike the dashboard's historical display logic, this module determines maturity
from an explicit, verified payment-source coverage watermark.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

SUCCESS_STATUS = "success"
RETENTION_MONTHS = (1, 2, 3, 4, 5, 6)
SUMMARY_MONTHS = (1, 3, 6)


def _require_columns(frame: pd.DataFrame, required: set[str], name: str) -> None:
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(f"{name} missing retention columns: {missing}")


def _last_complete_month(coverage_through: str | pd.Timestamp) -> pd.Period:
    """Return the last calendar month fully covered by the verified watermark."""
    date = pd.Timestamp(coverage_through).normalize()
    if pd.isna(date):
        raise ValueError("payments_complete_through must be a valid date.")
    period = date.to_period("M")
    return period if date.day == date.days_in_month else period - 1


def _segment_summary(
    base: pd.DataFrame,
    segment_column: str,
    *,
    retained_column: str = "M3_retained",
) -> pd.DataFrame:
    mature = base.loc[base["M3_mature"]].copy()
    if mature.empty:
        return pd.DataFrame(columns=[segment_column, "customers", "retained", "retention"])
    result = (
        mature.groupby(segment_column, dropna=True)
        .agg(
            customers=("customer_id", "nunique"),
            retained=(retained_column, "sum"),
        )
        .reset_index()
    )
    result["retention"] = result["retained"].div(result["customers"]).mul(100)
    return result.sort_values("retention", ascending=False).reset_index(drop=True)


def calculate_retention(
    customers: pd.DataFrame,
    rentals: pd.DataFrame,
    payments: pd.DataFrame,
    *,
    payments_complete_through: str | pd.Timestamp,
) -> dict[str, Any]:
    """Calculate cohort, pooled and segment retention with reconciliation QA.

    Returns DataFrames plus a JSON-serializable QA report. Inputs are copied;
    caller-owned source frames are never mutated.
    """
    _require_columns(customers, {"customer_id", "signup_date", "channel", "city"}, "customers")
    _require_columns(rentals, {"rental_id", "customer_id", "start_date", "product_category"}, "rentals")
    _require_columns(payments, {"rental_id", "payment_date", "status_clean"}, "payments")

    customer_work = customers[["customer_id", "signup_date", "channel", "city"]].copy()
    rental_work = rentals[["rental_id", "customer_id", "start_date", "product_category"]].copy()
    payment_work = payments[["rental_id", "payment_date", "status_clean"]].copy()

    customer_work["signup_date"] = pd.to_datetime(customer_work["signup_date"], errors="raise")
    rental_work["start_date"] = pd.to_datetime(rental_work["start_date"], errors="raise")
    payment_work["payment_date"] = pd.to_datetime(payment_work["payment_date"], errors="raise")
    if customer_work["signup_date"].isna().any() or rental_work["start_date"].isna().any() or payment_work["payment_date"].isna().any():
        raise ValueError("Retention inputs contain missing required dates.")

    last_complete_month = _last_complete_month(payments_complete_through)
    customer_work["cohort_month"] = customer_work["signup_date"].dt.to_period("M")
    customer_work["channel"] = customer_work["channel"].fillna("Unknown").astype("string").str.strip()
    customer_work["city"] = customer_work["city"].fillna("Unknown").astype("string").str.strip()

    successful = payment_work.loc[
        payment_work["status_clean"].astype("string").str.strip().str.lower().eq(SUCCESS_STATUS),
        ["rental_id", "payment_date"],
    ].copy()
    activity = successful.merge(
        rental_work[["rental_id", "customer_id"]],
        on="rental_id", how="inner", validate="many_to_one",
    )
    activity["activity_month"] = activity["payment_date"].dt.to_period("M")
    activity = activity[["customer_id", "activity_month"]].drop_duplicates()

    base = customer_work[["customer_id", "cohort_month", "channel", "city"]].copy()
    for month_number in RETENTION_MONTHS:
        target = f"M{month_number}_target"
        retained = f"M{month_number}_retained"
        mature = f"M{month_number}_mature"
        base[target] = base["cohort_month"] + month_number
        base[mature] = base[target].le(last_complete_month)
        lookup = activity.rename(columns={"activity_month": target}).assign(**{retained: True})
        base = base.merge(
            lookup[["customer_id", target, retained]],
            on=["customer_id", target], how="left", validate="one_to_one",
        )
        base[retained] = base[retained].eq(True)

    cohort_rows: list[dict[str, Any]] = []
    for cohort_month, group in base.groupby("cohort_month", sort=True):
        cohort_size = int(group["customer_id"].nunique())
        row: dict[str, Any] = {"cohort_month": str(cohort_month), "cohort_size": cohort_size}
        for month_number in RETENTION_MONTHS:
            mature_group = group.loc[group[f"M{month_number}_mature"]]
            if mature_group.empty:
                row[f"M{month_number}"] = np.nan
            else:
                row[f"M{month_number}"] = (
                    mature_group[f"M{month_number}_retained"].sum() / cohort_size * 100
                )
        cohort_rows.append(row)
    cohort_table = pd.DataFrame(cohort_rows)

    pooled_rows = []
    for month_number in SUMMARY_MONTHS:
        mature_group = base.loc[base[f"M{month_number}_mature"]]
        denominator = int(mature_group["customer_id"].nunique())
        numerator = int(mature_group.loc[
            mature_group[f"M{month_number}_retained"], "customer_id"
        ].nunique())
        rate = numerator / denominator * 100 if denominator else np.nan
        pooled_rows.append({
            "metric": f"M{month_number}",
            "retained_customers": numerator,
            "eligible_customers": denominator,
            "retention_pct": rate,
        })
    pooled = pd.DataFrame(pooled_rows)

    channel = _segment_summary(base, "channel")
    city = _segment_summary(base, "city")

    # First rented category: earliest rental date; exclude ties with multiple
    # categories on that same earliest date, matching the existing dashboard.
    first = rental_work.dropna(subset=["customer_id", "start_date", "product_category"]).copy()
    first_dates = first.groupby("customer_id")["start_date"].transform("min")
    first = first.loc[first["start_date"].eq(first_dates)]
    category_counts = first.groupby("customer_id")["product_category"].nunique()
    unambiguous_ids = category_counts.loc[category_counts.eq(1)].index
    first_category = (
        first.loc[first["customer_id"].isin(unambiguous_ids)]
        .drop_duplicates("customer_id")[["customer_id", "product_category"]]
        .rename(columns={"product_category": "first_rented_category"})
    )
    category_base = base.merge(first_category, on="customer_id", how="inner", validate="one_to_one")
    category = _segment_summary(category_base, "first_rented_category")

    # Independent, set-based reconciliation for pooled M1/M3/M6 and cohort cells.
    audit_activity = set(zip(activity["customer_id"], activity["activity_month"]))
    pooled_checks = []
    for month_number in SUMMARY_MONTHS:
        eligible = customer_work.loc[
            customer_work["cohort_month"].add(month_number).le(last_complete_month),
            ["customer_id", "cohort_month"],
        ]
        target_pairs = [
            (row.customer_id, row.cohort_month + month_number)
            for row in eligible.itertuples(index=False)
        ]
        independent_num = sum(pair in audit_activity for pair in target_pairs)
        independent_den = int(eligible["customer_id"].nunique())
        calculated = pooled.loc[pooled["metric"].eq(f"M{month_number}")].iloc[0]
        pooled_checks.append({
            "check_id": f"pooled_M{month_number}_reconciliation",
            "passed": independent_num == int(calculated["retained_customers"])
            and independent_den == int(calculated["eligible_customers"]),
        })

    cohort_checks = []
    for row in cohort_table.itertuples(index=False):
        cohort_period = pd.Period(row.cohort_month, freq="M")
        cohort_ids = customer_work.loc[
            customer_work["cohort_month"].eq(cohort_period), "customer_id"
        ].tolist()
        for month_number in RETENTION_MONTHS:
            if cohort_period + month_number > last_complete_month:
                continue
            independent_count = sum(
                (customer_id, cohort_period + month_number) in audit_activity
                for customer_id in cohort_ids
            )
            independent_rate = independent_count / len(cohort_ids) * 100 if cohort_ids else np.nan
            calculated_rate = getattr(row, f"M{month_number}")
            matches = pd.notna(calculated_rate) and abs(independent_rate - calculated_rate) < 1e-9
            cohort_checks.append(matches)

    # Independently rebuild M3 segment membership using direct customer-month
    # activity joins, then compare counts and rates with the production outputs.
    independent_segments = customer_work[
        ["customer_id", "cohort_month", "channel", "city"]
    ].copy()
    independent_segments["M3_target"] = independent_segments["cohort_month"] + 3
    independent_segments = independent_segments.loc[
        independent_segments["M3_target"].le(last_complete_month)
    ].merge(
        activity.rename(columns={"activity_month": "activity_target"}),
        left_on=["customer_id", "M3_target"],
        right_on=["customer_id", "activity_target"],
        how="left", validate="one_to_one",
    )
    independent_segments["independent_retained"] = independent_segments["activity_target"].notna()

    def _independent_segment(frame: pd.DataFrame, column: str) -> pd.DataFrame:
        if frame.empty:
            return pd.DataFrame(columns=[column, "customers", "retained", "retention"])
        result = (
            frame.groupby(column, dropna=True)
            .agg(
                customers=("customer_id", "nunique"),
                retained=("independent_retained", "sum"),
            )
            .reset_index()
        )
        result["retention"] = result["retained"].div(result["customers"]).mul(100)
        return result.sort_values(column).reset_index(drop=True)

    def _segment_matches(independent: pd.DataFrame, calculated: pd.DataFrame, column: str) -> bool:
        left = independent.sort_values(column).reset_index(drop=True)
        right = calculated.sort_values(column).reset_index(drop=True)
        if not left[column].astype(str).equals(right[column].astype(str)):
            return False
        for metric in ("customers", "retained"):
            if not left[metric].equals(right[metric]):
                return False
        return bool(np.allclose(left["retention"], right["retention"], rtol=0, atol=1e-9))

    independent_channel = _independent_segment(independent_segments, "channel")
    independent_city = _independent_segment(independent_segments, "city")
    independent_category_base = independent_segments.merge(
        first_category, on="customer_id", how="inner", validate="one_to_one"
    )
    independent_category = _independent_segment(
        independent_category_base, "first_rented_category"
    )

    segment_checks = [
        {"check_id": "channel_M3_reconciliation", "passed": _segment_matches(independent_channel, channel, "channel")},
        {"check_id": "city_M3_reconciliation", "passed": _segment_matches(independent_city, city, "city")},
        {"check_id": "first_category_M3_reconciliation", "passed": _segment_matches(independent_category, category, "first_rented_category")},
    ]

    checks = pooled_checks + [{
        "check_id": "cohort_matrix_reconciliation",
        "passed": all(cohort_checks),
        "observed_cells": len(cohort_checks),
    }] + segment_checks
    retention_qa = {
        "release_allowed": all(item["passed"] for item in checks),
        "checks": checks,
        "summary": {
            "checks": len(checks),
            "passed": sum(bool(item["passed"]) for item in checks),
            "failed": sum(not bool(item["passed"]) for item in checks),
        },
    }

    # Stable CSV-friendly month labels and values.
    return {
        "last_complete_month": str(last_complete_month),
        "pooled": pooled,
        "cohort": cohort_table,
        "channel": channel,
        "city": city,
        "first_rented_category": category,
        "qa": retention_qa,
    }
