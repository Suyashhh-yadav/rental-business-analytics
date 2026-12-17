"""Reproducible orchestration for the weekly Rental Business Analytics analytics run.

The pipeline is deliberately independent of Streamlit. It ingests source files,
validates them, calculates deterministic weekly KPIs, records an immutable run
package, and publishes only when the critical QA gate passes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from src.data_loader import load_data
from src.kpi_calculations import (
    align_weekly_kpis_to_calendar,
    build_week_options,
    calculate_weekly_kpis,
)
from src.quality_checks import run_quality_checks
from src.retention_calculations import calculate_retention
from src.ai_commentary import build_metric_registry, generate_commentary, render_weekly_summary
from src.publisher import publish_run

SOURCE_FILES = ("customers.txt", "rentals.txt", "payments.txt")
PIPELINE_VERSION = "1.4.0"


class PipelineError(RuntimeError):
    """Raised when a pipeline run cannot be completed safely."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_default(value: Any):
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n",
        encoding="utf-8",
    )


@contextmanager
def _process_lock(lock_path: Path, timeout_seconds: float = 300.0):
    """Acquire an OS-level exclusive lock shared by processes on this machine."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        acquired = False
        deadline = time.monotonic() + timeout_seconds
        try:
            if os.name == "nt":
                import msvcrt
                while not acquired:
                    try:
                        stream.seek(0)
                        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                        acquired = True
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out waiting for pipeline lock: {lock_path}")
                        time.sleep(0.1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
                acquired = True
            yield
        finally:
            if acquired:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _create_source_snapshot(source_dir: Path, snapshot_dir: Path) -> dict[str, dict[str, Any]]:
    """Copy and hash the exact source bytes that the pipeline will ingest."""
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, Any]] = {}
    for filename in SOURCE_FILES:
        source = source_dir / filename
        target = snapshot_dir / filename
        if not source.is_file():
            raise FileNotFoundError(f"Required source file not found: {source}")
        before = _sha256(source)
        shutil.copyfile(source, target)
        copied = _sha256(target)
        after = _sha256(source)
        if before != copied or copied != after:
            raise PipelineError(
                f"Source changed while snapshotting {filename}; no run was started."
            )
        manifest[filename] = {
            "size_bytes": target.stat().st_size,
            "sha256": copied,
        }
    return manifest


def _verify_run_artifacts(run_dir: Path, manifest: dict[str, Any]) -> None:
    """Reject incomplete or modified completed run packages before reuse."""
    manifest_path = run_dir / "manifest.json"
    checksum_path = run_dir / "manifest.sha256"
    if not checksum_path.is_file():
        raise PipelineError(f"Existing run manifest checksum is missing: {run_dir}")
    recorded_manifest_hash = checksum_path.read_text(encoding="utf-8").strip()
    if recorded_manifest_hash != _sha256(manifest_path):
        raise PipelineError(f"Existing run manifest failed integrity verification: {run_dir}")
    expected = manifest.get("output_artifacts")
    integrity = manifest.get("artifact_integrity")
    if not isinstance(expected, list) or not isinstance(integrity, dict):
        raise PipelineError(f"Existing run lacks an artifact integrity contract: {run_dir}")
    if set(expected) != set(integrity):
        raise PipelineError(f"Existing run artifact contract is inconsistent: {run_dir}")
    for name in expected:
        path = run_dir / name
        record = integrity.get(name, {})
        if not path.is_file():
            raise PipelineError(f"Existing run artifact is missing: {name}")
        if path.stat().st_size != record.get("size_bytes") or _sha256(path) != record.get("sha256"):
            raise PipelineError(f"Existing run artifact failed integrity verification: {name}")


def _input_manifest(source_dir: Path) -> dict[str, dict[str, Any]]:
    manifest = {}
    for filename in SOURCE_FILES:
        path = source_dir / filename
        if not path.is_file():
            raise FileNotFoundError(f"Required source file not found: {path}")
        manifest[filename] = {
            "size_bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
    return manifest


def _make_run_id(input_manifest: dict, watermarks: dict[str, str]) -> str:
    identity = {
        "pipeline_version": PIPELINE_VERSION,
        "inputs": input_manifest,
        "source_watermarks": watermarks,
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]


def _validate_watermarks(source_watermarks: dict[str, str] | None) -> dict[str, str]:
    """Validate inclusive coverage dates using the documented ISO date format."""
    if not isinstance(source_watermarks, dict):
        raise ValueError(
            "source_watermarks is required; provide rentals_complete_through "
            "and payments_complete_through dates."
        )
    required = {"rentals_complete_through", "payments_complete_through"}
    missing = required - set(source_watermarks)
    if missing:
        raise ValueError(f"Missing source completeness watermarks: {sorted(missing)}")

    normalized = {}
    for key in sorted(required):
        value = source_watermarks[key]
        if not isinstance(value, str):
            raise ValueError(f"Invalid source watermark for {key}; expected YYYY-MM-DD.")
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(
                f"Invalid source watermark for {key}; expected YYYY-MM-DD."
            ) from exc
        if parsed.isoformat() != value:
            raise ValueError(f"Invalid source watermark for {key}; expected YYYY-MM-DD.")
        normalized[key] = value
    return normalized


def _configure_run_logger(log_path: Path) -> logging.Logger:
    logger = logging.getLogger(f"rental_business_analytics.pipeline.{log_path.parent.name}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger


def _publish_run(run_dir: Path, published_dir: Path) -> None:
    """Delegate publication to the integrity-checking atomic publisher."""
    publish_run(run_dir, published_dir)


def _run_pipeline_unlocked(
    *,
    source_dir: Path | str,
    output_dir: Path | str,
    source_watermarks: dict[str, str],
    commentary_provider: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    commentary_provider_id: str = "disabled",
) -> dict[str, Any]:
    """Execute one idempotent weekly analytics run.

    ``source_watermarks`` must contain explicit source coverage dates. A run is
    identified by source-file hashes, watermarks and pipeline version. Repeating
    an identical run returns the existing run metadata without republishing.

    Run artifacts are written under ``outputs/runs/<run_id>``. Only QA-approved
    runs are copied atomically to ``outputs/published/<run_id>``.
    """
    source_path = Path(source_dir).resolve()
    output_path = Path(output_dir).resolve()
    watermarks = _validate_watermarks(source_watermarks)
    input_manifest = _input_manifest(source_path)
    if commentary_provider is None and commentary_provider_id != "disabled":
        raise ValueError("commentary_provider_id must be disabled when no provider is configured.")
    if commentary_provider is not None and (not commentary_provider_id or commentary_provider_id == "disabled"):
        raise ValueError("Provide a stable commentary_provider_id when a provider is configured.")
    run_id = _make_run_id(input_manifest, {**watermarks, "commentary_provider_id": commentary_provider_id})

    runs_root = output_path / "runs"
    published_root = output_path / "published"
    runs_root.mkdir(parents=True, exist_ok=True)
    published_root.mkdir(parents=True, exist_ok=True)
    final_run_dir = runs_root / run_id
    published_run_dir = published_root / run_id

    if final_run_dir.exists():
        manifest_path = final_run_dir / "manifest.json"
        if not manifest_path.is_file():
            raise PipelineError(f"Existing run directory is incomplete: {final_run_dir}")
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        if existing.get("input_files") != input_manifest:
            raise PipelineError("Run ID collision: existing manifest does not match inputs.")
        if existing.get("status") == "completed":
            _verify_run_artifacts(final_run_dir, existing)
        release_allowed = bool(existing.get("release_allowed"))
        if release_allowed:
            # Also verifies hashes when a publication already exists; do not
            # silently trust a previously published directory.
            _publish_run(final_run_dir, published_run_dir)
        return {
            "run_id": run_id,
            "run_directory": str(final_run_dir),
            "published_directory": str(published_run_dir) if release_allowed else None,
            "published": release_allowed and published_run_dir.exists(),
            "release_allowed": release_allowed,
            "already_processed": True,
            "manifest": existing,
        }

    temp_dir = Path(tempfile.mkdtemp(prefix=f".{run_id}.", dir=runs_root))
    started_at = datetime.now(timezone.utc)
    logger = _configure_run_logger(temp_dir / "run.log")

    try:
        logger.info("Pipeline run started: %s", run_id)
        try:
            customers, rentals, payments = load_data(source_path)
        except Exception as ingestion_error:
            qa_report = {
                "report_version": 1,
                "release_allowed": False,
                "summary": {
                    "total_checks": 1, "critical_checks": 1,
                    "warning_checks": 0, "info_checks": 0,
                    "critical_failures": 1, "warnings": 0,
                },
                "checks": [{
                    "check_id": "source_ingestion",
                    "severity": "critical",
                    "status": "failed",
                    "message": str(ingestion_error),
                }],
            }
            _write_json(temp_dir / "qa_report.json", qa_report)
            completed_at = datetime.now(timezone.utc)
            manifest = {
                "manifest_version": 1,
                "pipeline_version": PIPELINE_VERSION,
                "run_id": run_id,
                "status": "failed",
                "started_at_utc": started_at.isoformat(),
                "completed_at_utc": completed_at.isoformat(),
                "input_files": input_manifest,
                "source_watermarks": watermarks,
                "release_allowed": False,
                "published": False,
                "failure_stage": "ingestion",
                "failure_reason": str(ingestion_error),
            }
            _write_json(temp_dir / "manifest.json", manifest)
            logger.exception("Source ingestion failed: %s", ingestion_error)
            for handler in list(logger.handlers):
                handler.flush()
                logger.removeHandler(handler)
                handler.close()
            os.replace(temp_dir, final_run_dir)
            return {
                "run_id": run_id,
                "run_directory": str(final_run_dir),
                "published_directory": None,
                "published": False,
                "release_allowed": False,
                "already_processed": False,
                "qa_summary": qa_report["summary"],
                "failure_stage": "ingestion",
            }

        logger.info(
            "Loaded source rows customers=%d rentals=%d payments=%d",
            len(customers), len(rentals), len(payments),
        )

        qa_report = run_quality_checks(customers, rentals, payments)

        # Retention maturity is driven by the verified payment-source watermark,
        # never inferred from the latest transaction date in the file.
        retention = calculate_retention(
            customers,
            rentals,
            payments,
            payments_complete_through=watermarks["payments_complete_through"],
        )
        retention["pooled"].to_csv(temp_dir / "retention_pooled.csv", index=False)
        retention["cohort"].to_csv(temp_dir / "retention_cohorts.csv", index=False)
        retention["channel"].to_csv(temp_dir / "retention_channel.csv", index=False)
        retention["city"].to_csv(temp_dir / "retention_city.csv", index=False)
        retention["first_rented_category"].to_csv(
            temp_dir / "retention_first_rented_category.csv", index=False
        )
        _write_json(temp_dir / "retention_qa.json", retention["qa"])

        # Retention reconciliation is a critical release control. Any mismatch
        # blocks publication while retaining diagnostic run artifacts.
        retention_checks = [
            {
                "check_id": item["check_id"],
                "severity": "critical",
                "status": "passed" if item["passed"] else "failed",
                "message": (
                    "Retention calculation reconciles independently."
                    if item["passed"] else
                    "Retention calculation failed independent reconciliation."
                ),
                "observed": {k: v for k, v in item.items() if k != "passed"},
            }
            for item in retention["qa"]["checks"]
        ]
        qa_report.setdefault("checks", []).extend(retention_checks)
        summary = qa_report.setdefault("summary", {})
        summary["total_checks"] = summary.get("total_checks", len(qa_report["checks"]) - len(retention_checks)) + len(retention_checks)
        summary["critical_checks"] = summary.get("critical_checks", 0) + len(retention_checks)
        retention_failures = sum(item["status"] == "failed" for item in retention_checks)
        summary["critical_failures"] = summary.get("critical_failures", 0) + retention_failures
        summary.setdefault("warnings", 0)
        qa_report["release_allowed"] = qa_report["summary"]["critical_failures"] == 0
        _write_json(temp_dir / "qa_report.json", qa_report)
        logger.info(
            "QA completed release_allowed=%s critical_failures=%d warnings=%d",
            qa_report["release_allowed"],
            qa_report["summary"]["critical_failures"],
            qa_report["summary"]["warnings"],
        )

        weekly_kpis = calculate_weekly_kpis(rentals, payments)
        complete_weeks = build_week_options(
            rentals,
            payments,
            rentals_complete_through=watermarks["rentals_complete_through"],
            payments_complete_through=watermarks["payments_complete_through"],
        )
        weekly_kpis = align_weekly_kpis_to_calendar(
            weekly_kpis,
            complete_weeks,
        )
        weekly_kpis.to_csv(temp_dir / "weekly_kpis.csv", index_label="week_start")
        logger.info("Calculated %d complete reporting weeks", len(weekly_kpis))

        # Build deterministic metrics for the run package. An AI provider may
        # receive them only after every critical QA check has passed.
        metric_registry = build_metric_registry(weekly_kpis, retention["pooled"])
        if qa_report["release_allowed"]:
            commentary = generate_commentary(
                metric_registry,
                provider=commentary_provider,
                provider_id=commentary_provider_id,
            )
        else:
            commentary = {
                "commentary_version": 1,
                "status": "skipped_qa_blocked",
                "provider_id": commentary_provider_id,
                "executive_summary": None,
                "insights": [],
            }

        _write_json(temp_dir / "ai_commentary.json", commentary)
        (temp_dir / "weekly_summary.md").write_text(
            render_weekly_summary(metric_registry, commentary), encoding="utf-8"
        )
        logger.info("AI commentary status=%s", commentary["status"])

        completed_at = datetime.now(timezone.utc)
        manifest = {
            "manifest_version": 1,
            "pipeline_version": PIPELINE_VERSION,
            "run_id": run_id,
            "commentary_provider_id": commentary_provider_id,
            "commentary_status": commentary["status"],
            "status": "completed",
            "started_at_utc": started_at.isoformat(),
            "completed_at_utc": completed_at.isoformat(),
            "input_files": input_manifest,
            "source_watermarks": watermarks,
            "source_rows": {
                "customers": int(len(customers)),
                "rentals": int(len(rentals)),
                "payments": int(len(payments)),
            },
            "complete_reporting_weeks": int(len(weekly_kpis)),
            "output_artifacts": [
                "qa_report.json", "weekly_kpis.csv", "retention_pooled.csv", "retention_cohorts.csv",
                "retention_channel.csv", "retention_city.csv",
                "retention_first_rented_category.csv", "retention_qa.json",
                "ai_commentary.json", "weekly_summary.md",
            ],
            "artifact_integrity": {},
            "retention_last_complete_month": retention["last_complete_month"],
            "retention_eligible_customers": {
                row["metric"]: int(row["eligible_customers"])
                for row in retention["pooled"].to_dict(orient="records")
            },
            "release_allowed": bool(qa_report["release_allowed"]),
            "publication_approved": bool(qa_report["release_allowed"]),
        }
        manifest["artifact_integrity"] = {
            name: {"size_bytes": (temp_dir / name).stat().st_size, "sha256": _sha256(temp_dir / name)}
            for name in manifest["output_artifacts"]
        }
        _write_json(temp_dir / "manifest.json", manifest)
        (temp_dir / "manifest.sha256").write_text(
            _sha256(temp_dir / "manifest.json") + "\n", encoding="utf-8"
        )
        logger.info("Run artifacts prepared")
        logger.info(
            "Publication decision: %s",
            "approved" if qa_report["release_allowed"] else "blocked by critical QA failures",
        )
        for handler in list(logger.handlers):
            handler.flush()
            logger.removeHandler(handler)
            handler.close()

        # Atomic directory rename makes the run package visible only when all
        # required artifacts have been written successfully.
        os.replace(temp_dir, final_run_dir)

        if qa_report["release_allowed"]:
            _publish_run(final_run_dir, published_run_dir)

        return {
            "run_id": run_id,
            "run_directory": str(final_run_dir),
            "published_directory": str(published_run_dir) if qa_report["release_allowed"] else None,
            "published": bool(qa_report["release_allowed"]),
            "release_allowed": bool(qa_report["release_allowed"]),
            "already_processed": False,
            "qa_summary": qa_report["summary"],
            "complete_reporting_weeks": int(len(weekly_kpis)),
            "commentary_status": commentary["status"],
        }

    except Exception as exc:
        if logger.handlers:
            logger.exception("Pipeline run failed: %s", exc)
        for handler in list(logger.handlers):
            handler.flush()
            logger.removeHandler(handler)
            handler.close()
        if temp_dir.exists():
            failures_root = output_path / "failures"
            failures_root.mkdir(parents=True, exist_ok=True)
            failure_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            failure_dir = failures_root / f"{run_id}_{failure_id}"
            try:
                _write_json(temp_dir / "failure.json", {
                    "run_id": run_id,
                    "failed_at_utc": datetime.now(timezone.utc).isoformat(),
                    "exception_type": type(exc).__name__,
                    "failure_reason": str(exc),
                })
                os.replace(temp_dir, failure_dir)
            except OSError:
                shutil.rmtree(temp_dir, ignore_errors=True)
        raise PipelineError(
            f"Pipeline run {run_id} failed: {exc}. Diagnostic artifacts, when writable, "
            f"are retained under {output_path / 'failures'}."
        ) from exc
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def run_pipeline(
    *,
    source_dir: Path | str,
    output_dir: Path | str,
    source_watermarks: dict[str, str],
    commentary_provider: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    commentary_provider_id: str = "disabled",
) -> dict[str, Any]:
    """Run with a consistent input snapshot and cross-process output lock."""
    source_path = Path(source_dir).resolve()
    output_path = Path(output_dir).resolve()
    watermarks = _validate_watermarks(source_watermarks)
    output_path.mkdir(parents=True, exist_ok=True)
    with _process_lock(output_path / ".pipeline.lock"):
        with tempfile.TemporaryDirectory(prefix=".source-snapshot.", dir=output_path) as snapshot_name:
            snapshot_dir = Path(snapshot_name)
            _create_source_snapshot(source_path, snapshot_dir)
            return _run_pipeline_unlocked(
                source_dir=snapshot_dir,
                output_dir=output_path,
                source_watermarks=watermarks,
                commentary_provider=commentary_provider,
                commentary_provider_id=commentary_provider_id,
            )


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point for a scheduled or manual weekly run."""
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(
        description="Run the Rental Business Analytics weekly analytics pipeline."
    )
    parser.add_argument(
        "--source-dir", type=Path, default=project_root / "data",
        help="Directory containing customers.txt, rentals.txt and payments.txt.",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=project_root / "outputs",
        help="Directory for immutable run artifacts and approved publications.",
    )
    parser.add_argument(
        "--rentals-complete-through", required=True,
        help="Verified inclusive source-coverage date (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--payments-complete-through", required=True,
        help="Verified inclusive source-coverage date (YYYY-MM-DD).",
    )
    args = parser.parse_args(argv)

    try:
        result = run_pipeline(
            source_dir=args.source_dir,
            output_dir=args.output_dir,
            source_watermarks={
                "rentals_complete_through": args.rentals_complete_through,
                "payments_complete_through": args.payments_complete_through,
            },
        )
    except Exception as exc:
        print(f"PIPELINE ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2, default=_json_default))
    return 0 if result["release_allowed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
