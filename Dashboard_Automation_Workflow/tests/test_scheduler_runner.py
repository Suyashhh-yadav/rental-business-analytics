import json
import subprocess
from pathlib import Path

import pytest

from src.scheduler_runner import (
    SchedulerRunnerError,
    load_source_coverage,
    run_scheduled_pipeline,
)


def _project(tmp_path: Path, coverage: dict | None = None) -> tuple[Path, Path]:
    root = tmp_path / "project"
    (root / "data").mkdir(parents=True)
    (root / "ops").mkdir()
    coverage_path = root / "ops" / "source_coverage.json"
    if coverage is not None:
        coverage_path.write_text(json.dumps(coverage), encoding="utf-8")
    return root, coverage_path


def _valid_coverage():
    return {
        "rentals_complete_through": "2026-11-15",
        "payments_complete_through": "2026-11-15",
    }


def test_loads_verified_coverage_dates(tmp_path):
    root, coverage_path = _project(tmp_path, _valid_coverage())
    assert load_source_coverage(coverage_path) == _valid_coverage()


def test_missing_coverage_file_fails_closed(tmp_path):
    _, coverage_path = _project(tmp_path)
    with pytest.raises(SchedulerRunnerError, match="not found"):
        load_source_coverage(coverage_path)


@pytest.mark.parametrize("bad_date", ["", "2026-2-01", "2026-02-30", "15-11-2026", None])
def test_invalid_coverage_date_fails_closed(tmp_path, bad_date):
    coverage = _valid_coverage()
    coverage["payments_complete_through"] = bad_date
    _, coverage_path = _project(tmp_path, coverage)
    with pytest.raises(SchedulerRunnerError, match="payments_complete_through"):
        load_source_coverage(coverage_path)


def test_runner_persists_success_status_and_logs(tmp_path, monkeypatch):
    root, coverage_path = _project(tmp_path, _valid_coverage())
    calls = {}

    def fake_run(command, **kwargs):
        calls["command"] = command
        calls["kwargs"] = kwargs
        return subprocess.CompletedProcess(command, 0, stdout='{"run_id":"abc123","published":true}', stderr="")

    monkeypatch.setattr("src.scheduler_runner.subprocess.run", fake_run)
    result = run_scheduled_pipeline(
        project_root=root,
        coverage_file=coverage_path,
        log_dir="logs/weekly",
    )

    assert result["status"] == "succeeded"
    assert result["process_exit_code"] == 0
    assert result["pipeline_result"]["run_id"] == "abc123"
    assert calls["kwargs"]["cwd"] == root
    assert "--rentals-complete-through" in calls["command"]
    assert Path(result["stdout_log"]).read_text(encoding="utf-8").startswith("{")
    latest = json.loads((root / "logs/weekly/latest_status.json").read_text(encoding="utf-8"))
    assert latest["status"] == "succeeded"


def test_runner_preserves_release_blocked_exit_code(tmp_path, monkeypatch):
    root, coverage_path = _project(tmp_path, _valid_coverage())
    monkeypatch.setattr(
        "src.scheduler_runner.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 2, stdout='{"release_allowed":false}', stderr="QA blocked"),
    )
    result = run_scheduled_pipeline(project_root=root, coverage_file=coverage_path)
    assert result["status"] == "release_blocked"
    assert result["process_exit_code"] == 2
    assert "QA blocked" in Path(result["stderr_log"]).read_text(encoding="utf-8")


def test_runner_records_timeout(tmp_path, monkeypatch):
    root, coverage_path = _project(tmp_path, _valid_coverage())

    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, timeout=kwargs["timeout"], output="partial", stderr="stalled")

    monkeypatch.setattr("src.scheduler_runner.subprocess.run", timeout)
    result = run_scheduled_pipeline(project_root=root, coverage_file=coverage_path, timeout_seconds=5)
    assert result["status"] == "timed_out"
    assert result["process_exit_code"] == 124
    assert "partial" in Path(result["stdout_log"]).read_text(encoding="utf-8")


def test_invalid_coverage_does_not_launch_pipeline(tmp_path, monkeypatch):
    root, coverage_path = _project(tmp_path, {"rentals_complete_through": "2026-11-15"})

    def should_not_run(*args, **kwargs):
        pytest.fail("Pipeline must not launch with incomplete coverage metadata")

    monkeypatch.setattr("src.scheduler_runner.subprocess.run", should_not_run)
    result = run_scheduled_pipeline(project_root=root, coverage_file=coverage_path)
    assert result["status"] == "failed"
    assert result["process_exit_code"] == 1
    assert "Missing source coverage fields" in result["error"]
