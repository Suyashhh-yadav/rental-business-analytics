import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from src import pipeline


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = PROJECT_ROOT / "data"
WATERMARKS = {
    "rentals_complete_through": "2026-10-12",
    "payments_complete_through": "2026-10-12",
}


def _copy_sources(destination: Path) -> Path:
    destination.mkdir(parents=True)
    for filename in ("customers.txt", "rentals.txt", "payments.txt"):
        shutil.copy2(SOURCE_DIR / filename, destination / filename)
    return destination


def test_pipeline_creates_traceable_run_and_publishes_when_qa_passes(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    result = pipeline.run_pipeline(
        source_dir=source,
        output_dir=tmp_path / "outputs",
        source_watermarks=WATERMARKS,
    )

    run_dir = Path(result["run_directory"])
    published_dir = Path(result["published_directory"])
    assert result["release_allowed"] is True
    assert result["published"] is True
    assert (run_dir / "manifest.json").is_file()
    assert (run_dir / "qa_report.json").is_file()
    assert (run_dir / "weekly_kpis.csv").is_file()
    assert (run_dir / "retention_pooled.csv").is_file()
    assert (run_dir / "retention_cohorts.csv").is_file()
    assert (run_dir / "retention_channel.csv").is_file()
    assert (run_dir / "retention_city.csv").is_file()
    assert (run_dir / "retention_first_rented_category.csv").is_file()
    assert (run_dir / "retention_qa.json").is_file()
    assert (run_dir / "ai_commentary.json").is_file()
    assert (run_dir / "weekly_summary.md").is_file()
    assert (run_dir / "run.log").is_file()
    assert (published_dir / "PUBLISHED").is_file()
    assert (published_dir / "retention_pooled.csv").is_file()
    assert (published_dir / "weekly_summary.md").is_file()
    assert (published_dir / "publication_manifest.json").is_file()

    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["input_files"]["rentals.txt"]["sha256"]
    assert manifest["source_rows"] == {
        "customers": 500, "rentals": 660, "payments": 2155
    }
    assert manifest["complete_reporting_weeks"] > 0
    assert manifest["retention_last_complete_month"] == "2026-09"
    retention_qa = json.loads((run_dir / "retention_qa.json").read_text())
    assert retention_qa["release_allowed"] is True
    assert retention_qa["summary"]["failed"] == 0


def test_identical_inputs_are_idempotent(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    output = tmp_path / "outputs"
    first = pipeline.run_pipeline(
        source_dir=source, output_dir=output, source_watermarks=WATERMARKS
    )
    second = pipeline.run_pipeline(
        source_dir=source, output_dir=output, source_watermarks=WATERMARKS
    )

    assert first["run_id"] == second["run_id"]
    assert second["already_processed"] is True
    assert len(list((output / "runs").iterdir())) == 1
    assert len(list((output / "published").iterdir())) == 1


def test_critical_qa_failure_blocks_publication(tmp_path, monkeypatch):
    source = _copy_sources(tmp_path / "landing")

    def blocked_report(*frames):
        return {
            "release_allowed": False,
            "summary": {"critical_failures": 1, "warnings": 0},
            "checks": [{"check_id": "test_gate", "severity": "critical", "status": "failed"}],
        }

    monkeypatch.setattr(pipeline, "run_quality_checks", blocked_report)
    def forbidden_provider(_payload):
        raise AssertionError("AI provider must not run when QA is blocked.")

    output = tmp_path / "outputs"
    result = pipeline.run_pipeline(
        source_dir=source,
        output_dir=output,
        source_watermarks=WATERMARKS,
        commentary_provider=forbidden_provider,
        commentary_provider_id="qa-gate-test",
    )

    assert result["release_allowed"] is False
    assert result["published"] is False
    assert result["commentary_status"] == "skipped_qa_blocked"
    assert not (output / "published" / result["run_id"]).exists()
    run_dir = Path(result["run_directory"])
    assert (run_dir / "weekly_kpis.csv").is_file()
    commentary = json.loads((run_dir / "ai_commentary.json").read_text())
    assert commentary["status"] == "skipped_qa_blocked"
    assert commentary["insights"] == []


def test_ingestion_failure_is_recorded_and_never_published(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    rentals = pd.read_csv(source / "rentals.txt")
    rentals.loc[0, "status"] = "invalid_status"
    rentals.to_csv(source / "rentals.txt", index=False)

    output = tmp_path / "outputs"
    result = pipeline.run_pipeline(
        source_dir=source, output_dir=output, source_watermarks=WATERMARKS
    )

    assert result["failure_stage"] == "ingestion"
    assert result["release_allowed"] is False
    assert result["published"] is False
    qa = json.loads((Path(result["run_directory"]) / "qa_report.json").read_text())
    assert qa["checks"][0]["check_id"] == "source_ingestion"
    assert not (output / "published" / result["run_id"]).exists()


def test_pipeline_requires_explicit_source_watermarks(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    try:
        pipeline.run_pipeline(
            source_dir=source,
            output_dir=tmp_path / "outputs",
            source_watermarks=None,
        )
    except ValueError as exc:
        assert "source_watermarks is required" in str(exc)
    else:
        raise AssertionError("Expected missing watermarks to be rejected")


def test_provider_commentary_is_qualitative_and_published(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    def provider(payload):
        metric_id = next(iter(payload["metric_registry"]))
        return {
            "executive_summary": "Performance shows a pattern that deserves operational review.",
            "insights": [{"metric_id": metric_id,
                          "text": "Review the underlying operational drivers before changing policy."}],
        }
    result = pipeline.run_pipeline(
        source_dir=source, output_dir=tmp_path / "outputs",
        source_watermarks=WATERMARKS,
        commentary_provider=provider,
        commentary_provider_id="mock-provider-v1",
    )
    run_dir = Path(result["run_directory"])
    assert result["commentary_status"] == "generated"
    assert result["published"] is True
    commentary = json.loads((run_dir / "ai_commentary.json").read_text())
    assert commentary["status"] == "generated"
    summary = (run_dir / "weekly_summary.md").read_text()
    assert "Validated metrics" in summary
    assert "AI commentary" in summary


def test_provider_failure_does_not_block_deterministic_publication(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    def provider(_payload):
        raise TimeoutError("simulated provider outage")
    result = pipeline.run_pipeline(
        source_dir=source, output_dir=tmp_path / "outputs",
        source_watermarks=WATERMARKS,
        commentary_provider=provider,
        commentary_provider_id="mock-provider-v1",
    )
    run_dir = Path(result["run_directory"])
    assert result["release_allowed"] is True
    assert result["published"] is True
    assert result["commentary_status"] == "unavailable"
    assert (run_dir / "weekly_kpis.csv").is_file()
    assert (run_dir / "weekly_summary.md").is_file()


def test_watermarks_require_exact_iso_dates(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    invalid_values = ("2026-11-15T00:00:00", "15-11-2026", "2026-2-05")
    for invalid in invalid_values:
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            pipeline.run_pipeline(
                source_dir=source,
                output_dir=tmp_path / "outputs",
                source_watermarks={
                    "rentals_complete_through": invalid,
                    "payments_complete_through": "2026-11-15",
                },
            )


def test_existing_run_artifacts_are_verified_before_reuse(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    output = tmp_path / "outputs"
    first = pipeline.run_pipeline(
        source_dir=source, output_dir=output, source_watermarks=WATERMARKS
    )
    run_dir = Path(first["run_directory"])
    with (run_dir / "weekly_kpis.csv").open("a", encoding="utf-8") as stream:
        stream.write("tampered\n")
    with pytest.raises(pipeline.PipelineError, match="integrity verification"):
        pipeline.run_pipeline(
            source_dir=source, output_dir=output, source_watermarks=WATERMARKS
        )


def test_unexpected_processing_failure_preserves_diagnostics(tmp_path, monkeypatch):
    source = _copy_sources(tmp_path / "landing")

    def fail_calculation(*_args, **_kwargs):
        raise RuntimeError("simulated KPI engine failure")

    monkeypatch.setattr(pipeline, "calculate_weekly_kpis", fail_calculation)
    output = tmp_path / "outputs"
    with pytest.raises(pipeline.PipelineError, match="Diagnostic artifacts"):
        pipeline.run_pipeline(
            source_dir=source, output_dir=output, source_watermarks=WATERMARKS
        )

    failures = list((output / "failures").iterdir())
    assert len(failures) == 1
    failure = failures[0]
    details = json.loads((failure / "failure.json").read_text())
    assert details["exception_type"] == "RuntimeError"
    assert "simulated KPI engine failure" in details["failure_reason"]
    assert (failure / "run.log").is_file()


def test_concurrent_identical_runs_are_serialized_and_idempotent(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import time

    source = _copy_sources(tmp_path / "landing")
    output = tmp_path / "outputs"

    def provider(_payload):
        time.sleep(0.2)
        return {"executive_summary": "Review operating drivers.", "insights": []}

    def execute():
        return pipeline.run_pipeline(
            source_dir=source,
            output_dir=output,
            source_watermarks=WATERMARKS,
            commentary_provider=provider,
            commentary_provider_id="concurrency-test-v1",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: execute(), range(2)))

    assert results[0]["run_id"] == results[1]["run_id"]
    assert sorted(result["already_processed"] for result in results) == [False, True]
    assert len(list((output / "runs").iterdir())) == 1
    assert len(list((output / "published").iterdir())) == 1


def test_pipeline_uses_snapshot_even_if_landing_changes_after_snapshot(tmp_path, monkeypatch):
    source = _copy_sources(tmp_path / "landing")
    original_snapshot = pipeline._create_source_snapshot

    def snapshot_then_mutate(source_dir, snapshot_dir):
        manifest = original_snapshot(source_dir, snapshot_dir)
        rentals = pd.read_csv(source_dir / "rentals.txt")
        rentals.loc[0, "monthly_rent"] = rentals.loc[0, "monthly_rent"] + 100
        rentals.to_csv(source_dir / "rentals.txt", index=False)
        return manifest

    monkeypatch.setattr(pipeline, "_create_source_snapshot", snapshot_then_mutate)
    result = pipeline.run_pipeline(
        source_dir=source,
        output_dir=tmp_path / "outputs",
        source_watermarks=WATERMARKS,
    )
    manifest = json.loads((Path(result["run_directory"]) / "manifest.json").read_text())
    assert manifest["input_files"]["rentals.txt"]["sha256"] != pipeline._sha256(source / "rentals.txt")
    assert manifest["source_rows"]["rentals"] == 660


def test_existing_run_manifest_tampering_is_detected(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    output = tmp_path / "outputs"
    first = pipeline.run_pipeline(
        source_dir=source, output_dir=output, source_watermarks=WATERMARKS
    )
    run_dir = Path(first["run_directory"])
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["release_allowed"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(pipeline.PipelineError, match="manifest failed integrity"):
        pipeline.run_pipeline(
            source_dir=source, output_dir=output, source_watermarks=WATERMARKS
        )


def test_pipeline_includes_all_complete_weeks_through_november_15(tmp_path):
    source = _copy_sources(tmp_path / "landing")
    watermarks = {
        "rentals_complete_through": "2026-11-15",
        "payments_complete_through": "2026-11-15",
    }

    result = pipeline.run_pipeline(
        source_dir=source,
        output_dir=tmp_path / "outputs",
        source_watermarks=watermarks,
    )

    manifest = json.loads(
        (Path(result["run_directory"]) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["pipeline_version"] == "1.4.0"

    weekly = pd.read_csv(
        Path(result["run_directory"]) / "weekly_kpis.csv",
        parse_dates=["week_start"],
    ).set_index("week_start")

    expected_late_weeks = pd.date_range("2026-10-12", "2026-11-09", freq="7D")
    actual_late_weeks = weekly.loc[weekly.index >= pd.Timestamp("2026-10-12")]

    assert actual_late_weeks.index.equals(expected_late_weeks)
    assert actual_late_weeks.loc[pd.Timestamp("2026-10-12"), "new_rental_starts"] == 1
    assert (
        actual_late_weeks.loc[expected_late_weeks[1:], "new_rental_starts"] == 0
    ).all()

    # Payments continue after the last observed rental start and remain visible.
    assert actual_late_weeks["payment_attempts"].tolist() == [39, 50, 34, 32, 30]
    assert actual_late_weeks["successful_collections"].tolist() == [
        36266, 49054, 23376, 30269, 28974
    ]
    assert weekly.index.max() == pd.Timestamp("2026-11-09")
