"""Operational wrapper for scheduled weekly analytics execution.

This module validates source-coverage metadata, invokes the deterministic
pipeline with the active Python interpreter, and persists execution evidence.
It contains no KPI or business logic.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REQUIRED_WATERMARKS = (
    "rentals_complete_through",
    "payments_complete_through",
)


class SchedulerRunnerError(RuntimeError):
    """Raised when the scheduled execution cannot be prepared safely."""


def _parse_iso_date(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise SchedulerRunnerError(f"{field} must be a string in YYYY-MM-DD format.")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise SchedulerRunnerError(
            f"Invalid {field}; expected a real date in YYYY-MM-DD format."
        ) from exc
    if parsed.isoformat() != value:
        raise SchedulerRunnerError(f"Invalid {field}; expected YYYY-MM-DD.")
    return value


def load_source_coverage(path: str | Path) -> dict[str, str]:
    """Load explicitly verified source coverage dates from a JSON sidecar."""
    coverage_path = Path(path)
    if not coverage_path.is_file():
        raise SchedulerRunnerError(
            f"Source coverage file not found: {coverage_path}. "
            "Create it from ops/source_coverage.example.json and populate "
            "verified inclusive coverage dates."
        )
    try:
        payload = json.loads(coverage_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SchedulerRunnerError(f"Cannot read source coverage JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise SchedulerRunnerError("Source coverage file must contain a JSON object.")
    missing = [key for key in REQUIRED_WATERMARKS if key not in payload]
    if missing:
        raise SchedulerRunnerError(f"Missing source coverage fields: {missing}")
    return {key: _parse_iso_date(payload[key], key) for key in REQUIRED_WATERMARKS}


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _write_text(path: Path, content: str | bytes | None) -> None:
    if content is None:
        content = ""
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def run_scheduled_pipeline(
    *,
    project_root: str | Path,
    coverage_file: str | Path,
    source_dir: str | Path | None = None,
    output_dir: str | Path | None = None,
    log_dir: str | Path | None = None,
    timeout_seconds: int = 7200,
) -> dict[str, Any]:
    """Run the pipeline and persist stdout, stderr and a machine-readable status."""
    if sys.version_info < (3, 11):
        raise SchedulerRunnerError("Python 3.11 or newer is required for scheduled execution.")
    root = Path(project_root).resolve()
    if not root.is_dir():
        raise SchedulerRunnerError(f"Project root does not exist: {root}")
    if timeout_seconds <= 0:
        raise SchedulerRunnerError("timeout_seconds must be greater than zero.")

    def resolve(value: str | Path | None, default: str) -> Path:
        candidate = Path(value) if value is not None else root / default
        return candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()

    source_path = resolve(source_dir, "data")
    output_path = resolve(output_dir, "outputs")
    logs_path = resolve(log_dir, "logs/weekly")
    coverage_path = Path(coverage_file)
    coverage_path = coverage_path.resolve() if coverage_path.is_absolute() else (root / coverage_path).resolve()
    logs_path.mkdir(parents=True, exist_ok=True)

    started = datetime.now(timezone.utc)
    run_stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    stem = f"weekly_{run_stamp}_{os.getpid()}"
    stdout_path = logs_path / f"{stem}.stdout.log"
    stderr_path = logs_path / f"{stem}.stderr.log"
    status_path = logs_path / f"{stem}.status.json"
    latest_status_path = logs_path / "latest_status.json"

    status: dict[str, Any] = {
        "status_version": 1,
        "status": "preparing",
        "started_at_utc": started.isoformat(),
        "finished_at_utc": None,
        "project_root": str(root),
        "source_dir": str(source_path),
        "output_dir": str(output_path),
        "coverage_file": str(coverage_path),
        "python_executable": sys.executable,
        "timeout_seconds": timeout_seconds,
        "stdout_log": str(stdout_path),
        "stderr_log": str(stderr_path),
        "pipeline_exit_code": None,
        "pipeline_result": None,
        "error": None,
    }

    stdout = ""
    stderr = ""
    exit_code = 1
    try:
        watermarks = load_source_coverage(coverage_path)
        command = [
            sys.executable, "-m", "src.pipeline",
            "--source-dir", str(source_path),
            "--output-dir", str(output_path),
            "--rentals-complete-through", watermarks["rentals_complete_through"],
            "--payments-complete-through", watermarks["payments_complete_through"],
        ]
        status["status"] = "running"
        completed = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
        stdout, stderr = completed.stdout or "", completed.stderr or ""
        exit_code = int(completed.returncode)
        status["pipeline_exit_code"] = exit_code
        try:
            status["pipeline_result"] = json.loads(stdout)
        except json.JSONDecodeError:
            status["pipeline_result"] = None
        if exit_code == 0:
            status["status"] = "succeeded"
        elif exit_code == 2:
            status["status"] = "release_blocked"
        else:
            status["status"] = "failed"
            status["error"] = f"Pipeline exited with code {exit_code}."
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        status["status"] = "timed_out"
        status["error"] = f"Pipeline exceeded timeout of {timeout_seconds} seconds."
        exit_code = 124
    except Exception as exc:  # operational boundary: record and return a non-zero status
        status["status"] = "failed"
        status["error"] = f"{type(exc).__name__}: {exc}"
        exit_code = 1
    finally:
        finished = datetime.now(timezone.utc)
        status["finished_at_utc"] = finished.isoformat()
        status["duration_seconds"] = round((finished - started).total_seconds(), 3)
        status["process_exit_code"] = exit_code
        _write_text(stdout_path, stdout)
        _write_text(stderr_path, stderr)
        _write_json_atomic(status_path, status)
        _write_json_atomic(latest_status_path, status)

    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run and log the scheduled weekly analytics pipeline.")
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--coverage-file", type=Path, default=Path("ops/source_coverage.json"))
    parser.add_argument("--source-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--log-dir", type=Path, default=None)
    parser.add_argument("--timeout-seconds", type=int, default=7200)
    args = parser.parse_args(argv)
    result = run_scheduled_pipeline(
        project_root=args.project_root,
        coverage_file=args.coverage_file,
        source_dir=args.source_dir,
        output_dir=args.output_dir,
        log_dir=args.log_dir,
        timeout_seconds=args.timeout_seconds,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return int(result["process_exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
