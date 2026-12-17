"""Atomic publisher with a strict run and artifact integrity contract."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Iterable

DEFAULT_ARTIFACTS = (
    "manifest.json", "manifest.sha256", "qa_report.json", "weekly_kpis.csv",
    "retention_pooled.csv", "retention_cohorts.csv",
    "retention_channel.csv", "retention_city.csv",
    "retention_first_rented_category.csv", "retention_qa.json",
    "ai_commentary.json", "weekly_summary.md",
)


class PublicationError(RuntimeError):
    """Raised when an approved run cannot be safely published."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_artifact_path(root: Path, name: str) -> Path:
    candidate = Path(name)
    if candidate.is_absolute() or ".." in candidate.parts or len(candidate.parts) != 1:
        raise PublicationError(f"Unsafe artifact name: {name!r}")
    return root / candidate


def publish_run(
    run_directory: str | Path,
    published_directory: str | Path,
    *,
    artifacts: Iterable[str] = DEFAULT_ARTIFACTS,
) -> dict:
    """Publish the exact QA-approved artifact set using atomic directory rename."""
    source = Path(run_directory).resolve()
    destination = Path(published_directory).resolve()
    names = tuple(dict.fromkeys(artifacts))
    if not source.is_dir():
        raise PublicationError(f"Run directory does not exist: {source}")
    source_files = {name: _safe_artifact_path(source, name) for name in names}
    missing = [name for name, path in source_files.items() if not path.is_file()]
    if missing:
        raise PublicationError(f"Required publication artifacts are missing: {missing}")

    try:
        run_manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PublicationError("Run manifest is missing or invalid.") from exc
    checksum_path = source / "manifest.sha256"
    if (not checksum_path.is_file()
            or checksum_path.read_text(encoding="utf-8").strip() != _sha256(source / "manifest.json")):
        raise PublicationError("Run manifest checksum verification failed.")
    if run_manifest.get("run_id") != source.name:
        raise PublicationError("Run manifest identity does not match its directory.")
    if run_manifest.get("status") != "completed" or not run_manifest.get("release_allowed"):
        raise PublicationError("Only completed, QA-approved runs can be published.")

    output_names = run_manifest.get("output_artifacts")
    integrity = run_manifest.get("artifact_integrity")
    if not isinstance(output_names, list) or not isinstance(integrity, dict):
        raise PublicationError("Run manifest has no valid artifact integrity contract.")
    if set(output_names) != set(integrity):
        raise PublicationError("Run manifest artifact integrity contract is incomplete.")
    expected_names = set(output_names) | {"manifest.json", "manifest.sha256"}
    if set(names) != expected_names:
        raise PublicationError("Publication artifact set does not match the run manifest contract.")

    for name in output_names:
        source_file = _safe_artifact_path(source, name)
        record = integrity[name]
        if (not source_file.is_file()
                or source_file.stat().st_size != record.get("size_bytes")
                or _sha256(source_file) != record.get("sha256")):
            raise PublicationError(f"Source run artifact failed integrity verification: {name}")

    if destination.exists():
        manifest_path = destination / "publication_manifest.json"
        marker_path = destination / "PUBLISHED"
        if not manifest_path.is_file() or not marker_path.is_file():
            raise PublicationError(f"Existing publication is incomplete: {destination}")
        try:
            existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PublicationError("Existing publication manifest is unreadable") from exc
        recorded = existing.get("artifacts")
        if existing.get("run_id") != source.name or not isinstance(recorded, dict):
            raise PublicationError("Existing publication identity is invalid.")
        if set(recorded) != set(names):
            raise PublicationError("Existing publication artifact set does not match contract")
        if marker_path.read_text(encoding="utf-8").strip() != f"run_id={source.name}":
            raise PublicationError("Existing publication marker does not match run ID")
        actual_entries = {path.name for path in destination.iterdir()}
        expected_entries = set(names) | {"publication_manifest.json", "PUBLISHED"}
        if actual_entries != expected_entries:
            raise PublicationError("Existing publication contains missing or unexpected files")
        for name in names:
            target = _safe_artifact_path(destination, name)
            metadata = recorded[name]
            if (not target.is_file()
                    or target.stat().st_size != metadata.get("size_bytes")
                    or _sha256(target) != metadata.get("sha256")):
                raise PublicationError(f"Existing publication failed integrity check: {name}")
        return {"published": True, "already_published": True,
                "directory": str(destination), "artifact_count": len(names)}

    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{destination.name}.", dir=destination.parent))
    try:
        artifact_manifest = {}
        for name, source_file in source_files.items():
            target_file = _safe_artifact_path(staging, name)
            shutil.copy2(source_file, target_file)
            artifact_manifest[name] = {
                "size_bytes": target_file.stat().st_size,
                "sha256": _sha256(target_file),
            }
        publication_manifest = {
            "publication_version": 2,
            "run_id": source.name,
            "artifacts": artifact_manifest,
        }
        (staging / "publication_manifest.json").write_text(
            json.dumps(publication_manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        (staging / "PUBLISHED").write_text(f"run_id={source.name}\n", encoding="utf-8")
        os.replace(staging, destination)
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise PublicationError(f"Atomic publication failed: {exc}") from exc
    return {"published": True, "already_published": False,
            "directory": str(destination), "artifact_count": len(names)}
