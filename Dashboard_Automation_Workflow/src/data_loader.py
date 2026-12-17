from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

REQUIRED_COLUMNS = {
    "customers": {"customer_id", "city", "signup_date", "channel"},
    "rentals": {
        "rental_id", "customer_id", "product_category",
        "start_date", "end_date", "monthly_rent", "status",
    },
    "payments": {
        "payment_id", "rental_id", "payment_date", "amount", "status",
    },
}

ALLOWED_RENTAL_STATUSES = {"active", "closed"}
ALLOWED_PAYMENT_STATUSES = {"success", "failed"}


def _read(name: str, data_dir: Path) -> pd.DataFrame:
    """Read one source file and validate its required column contract."""
    path = data_dir / f"{name}.txt"

    if not path.is_file():
        raise FileNotFoundError(f"Missing {name}.txt in {DATA_DIR}")

    df = pd.read_csv(path)
    missing = REQUIRED_COLUMNS[name] - set(df.columns)

    if missing:
        raise ValueError(f"{name}.txt missing columns: {sorted(missing)}")

    return df


def _clean_key(df: pd.DataFrame, column: str) -> None:
    df[column] = df[column].astype("string").str.strip()
    if df[column].isna().any() or df[column].eq("").any():
        raise ValueError(f"{column} contains missing or blank values.")


def _clean_text(df: pd.DataFrame, column: str) -> None:
    """Trim required descriptive fields and reject null/blank values."""
    df[column] = df[column].astype("string").str.strip()
    if df[column].isna().any() or df[column].eq("").any():
        raise ValueError(f"{column} contains missing or blank values.")


def _check_unique(df: pd.DataFrame, column: str, table_name: str) -> None:
    duplicates = df[column].duplicated(keep=False)
    if duplicates.any():
        examples = df.loc[duplicates, column].astype(str).unique()[:5].tolist()
        raise ValueError(
            f"{table_name}.{column} contains duplicate keys. Examples: {examples}"
        )


def _parse_required_date(df: pd.DataFrame, column: str) -> None:
    parsed = pd.to_datetime(df[column], format="mixed", errors="coerce")
    if parsed.isna().any():
        raise ValueError(f"{column} contains missing or invalid dates.")
    df[column] = parsed


def _parse_optional_date(df: pd.DataFrame, column: str) -> None:
    """Parse nullable dates while rejecting nonblank, unparseable values."""
    raw = df[column]
    parsed = pd.to_datetime(raw, format="mixed", errors="coerce")
    invalid = raw.notna() & raw.astype("string").str.strip().ne("") & parsed.isna()
    if invalid.any():
        raise ValueError(f"{column} contains invalid dates.")
    df[column] = parsed


def _clean_status(df: pd.DataFrame, column: str, allowed: set[str]) -> None:
    cleaned = df[column].astype("string").str.strip().str.lower()
    if cleaned.isna().any() or cleaned.eq("").any():
        raise ValueError(f"{column} contains missing or blank values.")

    unexpected = sorted(set(cleaned.unique()) - allowed)
    if unexpected:
        raise ValueError(f"Unexpected {column} values: {unexpected}")

    df["status_clean"] = cleaned


def load_data(data_dir: Path | str | None = None):
    """Load and validate customers, rentals and payments.

    ``data_dir`` defaults to the project data directory. Supplying it allows
    scheduled runs and tests to use an explicit, controlled landing location.
    Returns the same three-dataframe tuple used by the dashboard. The original
    status columns are retained; normalized values are exposed as status_clean.
    """
    source_dir = Path(data_dir).resolve() if data_dir is not None else DATA_DIR
    customers = _read("customers", source_dir)
    rentals = _read("rentals", source_dir)
    payments = _read("payments", source_dir)

    # Keys and required descriptive fields.
    for df, column in (
        (customers, "customer_id"),
        (rentals, "rental_id"),
        (rentals, "customer_id"),
        (payments, "payment_id"),
        (payments, "rental_id"),
    ):
        _clean_key(df, column)

    for df, column in (
        (customers, "city"),
        (customers, "channel"),
        (rentals, "product_category"),
    ):
        _clean_text(df, column)

    # Primary-key validation.
    _check_unique(customers, "customer_id", "customers")
    _check_unique(rentals, "rental_id", "rentals")
    _check_unique(payments, "payment_id", "payments")

    # Date validation. Rental end_date is nullable for active rentals.
    _parse_required_date(customers, "signup_date")
    _parse_required_date(rentals, "start_date")
    _parse_optional_date(rentals, "end_date")
    _parse_required_date(payments, "payment_date")

    if (rentals["end_date"].notna() &
            (rentals["end_date"] < rentals["start_date"])).any():
        raise ValueError("Rental end_date cannot be earlier than start_date.")

    # Numeric fields must be parseable and strictly positive.
    rentals["monthly_rent"] = pd.to_numeric(
        rentals["monthly_rent"], errors="coerce"
    )
    if rentals["monthly_rent"].isna().any():
        raise ValueError("Monthly rent contains missing or invalid values.")
    if (rentals["monthly_rent"] <= 0).any():
        raise ValueError("Monthly rent must be positive.")

    payments["amount"] = pd.to_numeric(payments["amount"], errors="coerce")
    if payments["amount"].isna().any():
        raise ValueError("Payment amounts contain missing or invalid values.")
    if (payments["amount"] <= 0).any():
        raise ValueError("Payment amounts must be positive.")

    # Consistent, non-null status contracts for both fact tables.
    _clean_status(rentals, "status", ALLOWED_RENTAL_STATUSES)
    _clean_status(payments, "status", ALLOWED_PAYMENT_STATUSES)

    active_without_end = (
        rentals["status_clean"].eq("active") & rentals["end_date"].notna()
    )
    closed_without_end = (
        rentals["status_clean"].eq("closed") & rentals["end_date"].isna()
    )
    if active_without_end.any():
        raise ValueError("Active rentals must not have an end_date.")
    if closed_without_end.any():
        raise ValueError("Closed rentals must have an end_date.")

    # Referential integrity.
    unmatched_rentals = rentals.loc[
        ~rentals["customer_id"].isin(customers["customer_id"]), "rental_id"
    ]
    if not unmatched_rentals.empty:
        raise ValueError(
            f"{len(unmatched_rentals)} rentals reference unknown customers."
        )

    unmatched_payments = payments.loc[
        ~payments["rental_id"].isin(rentals["rental_id"]), "payment_id"
    ]
    if not unmatched_payments.empty:
        raise ValueError(
            f"{len(unmatched_payments)} payments reference unknown rentals."
        )

    # A customer cannot rent before their recorded signup date.
    signup_by_customer = customers.set_index("customer_id")["signup_date"]
    rental_signup_dates = rentals["customer_id"].map(signup_by_customer)
    if (rentals["start_date"] < rental_signup_dates).any():
        raise ValueError("A rental starts before its customer's signup date.")

    # Payment dates before the rental starts are structurally invalid. Payments
    # after end_date are intentionally retained for downstream reconciliation QA.
    rental_start_by_id = rentals.set_index("rental_id")["start_date"]
    payment_rental_starts = payments["rental_id"].map(rental_start_by_id)
    if (payments["payment_date"] < payment_rental_starts).any():
        raise ValueError("A payment occurs before its rental start_date.")

    return customers, rentals, payments
