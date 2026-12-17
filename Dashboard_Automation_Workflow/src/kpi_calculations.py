"""Deterministic weekly KPI calculations for the Rental Business Analytics dashboard."""

from __future__ import annotations

import pandas as pd


SUCCESS_PAYMENT_STATUSES = {"success"}


def _week_start(dates: pd.Series) -> pd.Series:
    """Return Monday week-start timestamps for Monday–Sunday reporting weeks."""
    parsed = pd.to_datetime(dates, errors="raise")
    return parsed.dt.to_period("W-SUN").dt.start_time


def calculate_weekly_kpis(rentals: pd.DataFrame, payments: pd.DataFrame) -> pd.DataFrame:
    """Calculate rental starts and payment performance by calendar week.

    A week with no payment attempts has an undefined success rate (NaN), not
    0%. Payment success follows the loader's normalized status contract.
    """
    required_rentals = {"rental_id", "start_date"}
    required_payments = {"payment_date", "amount", "status_clean"}
    missing_rentals = required_rentals - set(rentals.columns)
    missing_payments = required_payments - set(payments.columns)
    if missing_rentals:
        raise ValueError(f"rentals missing KPI columns: {sorted(missing_rentals)}")
    if missing_payments:
        raise ValueError(f"payments missing KPI columns: {sorted(missing_payments)}")

    rental_work = rentals[["rental_id", "start_date"]].copy()
    rental_work["week_start"] = _week_start(rental_work["start_date"])
    rental_counts = (
        rental_work.groupby("week_start")["rental_id"]
        .nunique()
        .rename("new_rental_starts")
    )

    payment_work = payments[["payment_date", "amount", "status_clean"]].copy()
    payment_work["week_start"] = _week_start(payment_work["payment_date"])
    payment_work["is_success"] = payment_work["status_clean"].eq("success")
    payment_work["successful_amount"] = payment_work["amount"].where(
        payment_work["is_success"], 0
    )

    payment_weekly = payment_work.groupby("week_start").agg(
        payment_attempts=("status_clean", "size"),
        successful_attempts=("is_success", "sum"),
        successful_collections=("successful_amount", "sum"),
    )
    payment_weekly["payment_success_rate"] = (
        payment_weekly["successful_attempts"]
        .div(payment_weekly["payment_attempts"])
        .mul(100)
    )

    return (
        rental_counts.to_frame()
        .join(payment_weekly, how="outer")
        .sort_index()
        .rename_axis("week_start")
    )


def build_week_options(
    rentals: pd.DataFrame,
    payments: pd.DataFrame,
    *,
    rentals_complete_through=None,
    payments_complete_through=None,
) -> list[dict]:
    """Build complete Monday–Sunday week options.

    When both source watermarks are supplied, only weeks ending on or before
    the earlier watermark are returned. This is the required mode for an
    automated run. Without watermarks, the dashboard retains its historical
    date-boundary heuristic for backwards compatibility; observed event dates
    do not prove source completeness.
    """
    if rentals.empty or payments.empty:
        return []

    if (rentals_complete_through is None) != (payments_complete_through is None):
        raise ValueError("Provide both source completeness watermarks, or neither.")

    if rentals_complete_through is not None:
        coverage_end = min(
            pd.Timestamp(rentals_complete_through).normalize(),
            pd.Timestamp(payments_complete_through).normalize(),
        )
        first_observed = min(
            pd.to_datetime(rentals["start_date"]).min(),
            pd.to_datetime(payments["payment_date"]).min(),
        ).normalize()
        first_week_start = _week_start(pd.Series([first_observed])).iloc[0]
        # Do not offer a partial first week; require the full Monday–Sunday
        # interval to be within the declared source coverage.
        first_full_monday = first_week_start
        if first_observed > first_full_monday:
            first_full_monday += pd.Timedelta(days=7)
        last_full_monday = (
            _week_start(pd.Series([coverage_end])).iloc[0] - pd.Timedelta(days=7)
            if coverage_end < _week_start(pd.Series([coverage_end])).iloc[0] + pd.Timedelta(days=6)
            else _week_start(pd.Series([coverage_end])).iloc[0]
        )
    else:
        # Compatibility mode for the existing static dashboard only.
        first_available = max(rentals["start_date"].min(), payments["payment_date"].min())
        last_available = min(rentals["start_date"].max(), payments["payment_date"].max())
        first_full_monday = _week_start(pd.Series([first_available])).iloc[0] + pd.Timedelta(days=7)
        last_full_monday = _week_start(pd.Series([last_available])).iloc[0] - pd.Timedelta(days=7)

    if first_full_monday > last_full_monday:
        return []

    result = []
    for week_start in pd.date_range(first_full_monday, last_full_monday, freq="7D"):
        week_end = week_start + pd.Timedelta(days=6)
        result.append({
            "week_start": week_start,
            "week_end": week_end,
            "label": f"{week_start:%d %b %Y} – {week_end:%d %b %Y}",
        })
    return result


def get_week_comparison(weekly: pd.DataFrame, start) -> tuple[dict | None, dict | None]:
    """Return selected and preceding week metrics, preserving undefined rates."""
    start = pd.Timestamp(start).normalize()

    def row(date):
        if date not in weekly.index:
            return None
        values = weekly.loc[date]
        attempts_value = values.get("payment_attempts", 0)
        attempts = int(attempts_value) if pd.notna(attempts_value) else 0
        successes_value = values.get("successful_attempts", 0)
        successes = int(successes_value) if pd.notna(successes_value) else 0
        rate = successes / attempts * 100 if attempts else float("nan")
        return {
            "week_start": date,
            "new_rental_starts": int(values["new_rental_starts"])
            if pd.notna(values.get("new_rental_starts")) else 0,
            "successful_collections": float(values["successful_collections"])
            if pd.notna(values.get("successful_collections")) else 0.0,
            "payment_success_rate": rate,
        }

    return row(start), row(start - pd.Timedelta(days=7))


def format_inr(value: float) -> str:
    n = int(round(value))
    sign, digits = ("-" if n < 0 else ""), str(abs(n))
    if len(digits) <= 3:
        grouped = digits
    else:
        groups, rest = [digits[-3:]], digits[:-3]
        while rest:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        grouped = ",".join(groups)
    return f"{sign}₹{grouped}"


def align_weekly_kpis_to_calendar(
    weekly: pd.DataFrame,
    week_options: list[dict],
) -> pd.DataFrame:
    """Align observed weekly KPIs to the complete reporting calendar.

    Missing weekly aggregates inside the declared complete reporting window
    represent zero recorded activity. Payment success rate is deliberately
    left as NaN when there are no attempts because the rate is undefined.
    """
    required_columns = {
        "new_rental_starts",
        "payment_attempts",
        "successful_attempts",
        "successful_collections",
        "payment_success_rate",
    }
    missing_columns = required_columns - set(weekly.columns)
    if missing_columns:
        raise ValueError(
            f"weekly KPI frame is missing columns: {sorted(missing_columns)}"
        )

    week_starts = pd.DatetimeIndex(
        [pd.Timestamp(item["week_start"]).normalize() for item in week_options],
        name="week_start",
    )
    if week_starts.has_duplicates:
        raise ValueError("Reporting calendar contains duplicate week starts.")

    if not isinstance(weekly.index, pd.DatetimeIndex):
        raise TypeError("weekly KPI index must be a DatetimeIndex.")
    if not weekly.index.is_unique:
        raise ValueError("weekly KPI index must contain unique week starts.")

    aligned = weekly.copy()
    aligned.index = pd.DatetimeIndex(
        pd.to_datetime(aligned.index).normalize(),
        name="week_start",
    )
    aligned = aligned.reindex(week_starts)

    count_columns = (
        "new_rental_starts",
        "payment_attempts",
        "successful_attempts",
    )
    aligned.loc[:, count_columns] = (
        aligned.loc[:, count_columns].fillna(0).astype("int64")
    )
    aligned["successful_collections"] = aligned["successful_collections"].fillna(0.0)

    # Do not fill payment_success_rate: 0 attempts means the rate is undefined.
    return aligned
