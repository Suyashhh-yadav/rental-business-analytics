import shutil

import pandas as pd
import pytest

from src import data_loader


@pytest.fixture
def source_dir(tmp_path, monkeypatch):
    original = data_loader.DATA_DIR
    for filename in ("customers.txt", "rentals.txt", "payments.txt"):
        shutil.copy(original / filename, tmp_path / filename)
    monkeypatch.setattr(data_loader, "DATA_DIR", tmp_path)
    return tmp_path


def _edit(path, filename, column, row, value):
    frame = pd.read_csv(path / filename)
    frame.loc[row, column] = value
    frame.to_csv(path / filename, index=False)


def test_loads_current_source_data_and_preserves_known_exceptions(source_dir):
    customers, rentals, payments = data_loader.load_data()

    assert (len(customers), len(rentals), len(payments)) == (500, 660, 2155)
    assert rentals["status_clean"].value_counts().to_dict() == {
        "closed": 423, "active": 237
    }
    assert payments["status_clean"].value_counts().to_dict() == {
        "success": 1927, "failed": 228
    }
    assert rentals.loc[rentals["status_clean"].eq("active"), "end_date"].isna().all()

    payment_rentals = payments.merge(rentals[["rental_id", "end_date"]], on="rental_id")
    assert (payment_rentals["payment_date"] > payment_rentals["end_date"]).sum() == 332


def test_rejects_missing_payment_status(source_dir):
    _edit(source_dir, "payments.txt", "status", 0, " ")
    with pytest.raises(ValueError, match="status contains missing or blank"):
        data_loader.load_data()


def test_rejects_unknown_rental_status(source_dir):
    _edit(source_dir, "rentals.txt", "status", 0, "pending")
    with pytest.raises(ValueError, match="Unexpected status values"):
        data_loader.load_data()


def test_rejects_nonpositive_monthly_rent(source_dir):
    _edit(source_dir, "rentals.txt", "monthly_rent", 0, 0)
    with pytest.raises(ValueError, match="Monthly rent must be positive"):
        data_loader.load_data()


def test_rejects_invalid_nonblank_end_date(source_dir):
    _edit(source_dir, "rentals.txt", "end_date", 0, "not-a-date")
    with pytest.raises(ValueError, match="end_date contains invalid dates"):
        data_loader.load_data()


def test_rejects_active_rental_with_end_date(source_dir):
    rentals = pd.read_csv(source_dir / "rentals.txt")
    active_row = rentals.index[rentals["status"].eq("active")][0]
    _edit(source_dir, "rentals.txt", "end_date", active_row, "2026-10-01")
    with pytest.raises(ValueError, match="Active rentals must not have an end_date"):
        data_loader.load_data()


def test_rejects_payment_before_rental_start(source_dir):
    payments = pd.read_csv(source_dir / "payments.txt")
    _edit(source_dir, "payments.txt", "payment_date", 0, "2025-12-01")
    with pytest.raises(ValueError, match="payment occurs before its rental start_date"):
        data_loader.load_data()
