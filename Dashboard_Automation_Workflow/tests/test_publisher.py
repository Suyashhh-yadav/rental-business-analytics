import hashlib
import json
from pathlib import Path

import pytest

from src.publisher import PublicationError, publish_run


def _run_dir(tmp_path):
    run = tmp_path / "runs" / "abc123"
    run.mkdir(parents=True)
    artifacts = ("qa_report.json", "weekly_kpis.csv")
    integrity = {}
    for name in artifacts:
        path = run / name
        path.write_text(name, encoding="utf-8")
        integrity[name] = {
            "size_bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    manifest = {
        "run_id": run.name,
        "status": "completed",
        "release_allowed": True,
        "output_artifacts": list(artifacts),
        "artifact_integrity": integrity,
    }
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run / "manifest.sha256").write_text(
        hashlib.sha256((run / "manifest.json").read_bytes()).hexdigest() + "\n",
        encoding="utf-8",
    )
    return run


ARTIFACTS = ("manifest.json", "manifest.sha256", "qa_report.json", "weekly_kpis.csv")


def test_publisher_copies_artifacts_and_writes_integrity_manifest(tmp_path):
    run = _run_dir(tmp_path)
    published = tmp_path / "published" / run.name
    result = publish_run(run, published, artifacts=ARTIFACTS)
    assert result["published"] is True
    assert (published / "PUBLISHED").is_file()
    manifest = json.loads((published / "publication_manifest.json").read_text())
    assert set(manifest["artifacts"]) == set(ARTIFACTS)


def test_publisher_is_idempotent_for_intact_destination(tmp_path):
    run = _run_dir(tmp_path)
    published = tmp_path / "published" / run.name
    publish_run(run, published, artifacts=ARTIFACTS)
    result = publish_run(run, published, artifacts=ARTIFACTS)
    assert result["already_published"] is True


def test_publisher_rejects_corrupt_existing_publication(tmp_path):
    run = _run_dir(tmp_path)
    published = tmp_path / "published" / run.name
    publish_run(run, published, artifacts=ARTIFACTS)
    (published / "weekly_kpis.csv").write_text("tampered", encoding="utf-8")
    with pytest.raises(PublicationError, match="integrity"):
        publish_run(run, published, artifacts=ARTIFACTS)


def test_publisher_rejects_missing_required_artifact(tmp_path):
    run = _run_dir(tmp_path)
    (run / "weekly_kpis.csv").unlink()
    with pytest.raises(PublicationError, match="missing"):
        publish_run(run, tmp_path / "published" / run.name, artifacts=ARTIFACTS)


def test_publisher_rejects_incomplete_artifact_contract(tmp_path):
    run = _run_dir(tmp_path)
    with pytest.raises(PublicationError, match="contract"):
        publish_run(run, tmp_path / "published" / run.name,
                    artifacts=("manifest.json", "qa_report.json"))


def test_publisher_rejects_modified_run_source_artifact(tmp_path):
    run = _run_dir(tmp_path)
    (run / "weekly_kpis.csv").write_text("changed after manifest", encoding="utf-8")
    with pytest.raises(PublicationError, match="Source run artifact"):
        publish_run(run, tmp_path / "published" / run.name, artifacts=ARTIFACTS)
