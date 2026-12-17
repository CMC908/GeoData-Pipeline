"""End-to-end run of the 12-step master pipeline on the real cached raw data
(offline), writing outputs to a temporary folder and loading the test database."""

from __future__ import annotations

import os

import pytest

from geodata_pipeline.utils.config_loader import PROJECT_ROOT, load_config
from tests.conftest import postgis_engine

pytestmark = [pytest.mark.integration, pytest.mark.slow]
RAW = PROJECT_ROOT / "data" / "raw" / "mount_isa"


def _cfg(tmp_path):
    over = {"paths": {k: str(tmp_path / k) for k in ("staging", "processed", "exports", "outputs", "logs",
                                                      "reports", "maps", "benchmarks")}}
    over["paths"]["raw"] = str(PROJECT_ROOT / "data" / "raw")
    return load_config("australia", over)


@pytest.mark.skipif(not (RAW / "geochemistry").exists(), reason="real raw data not downloaded")
def test_master_pipeline_offline_without_db(tmp_path):
    from geodata_pipeline.pipelines.master_pipeline import run_master

    r = run_master(_cfg(tmp_path), use_db=False, offline=True, only_datasets=["geochemistry", "mineral_occurrences",
                                                                              "province", "magnetics"])
    status = {s.name: s.status for s in r.steps}
    assert r.status == "partial", r.error
    assert status["load_database"] == "skipped" and status["integrate_datasets"] == "succeeded"
    assert (tmp_path / "processed" / "mount_isa" / "integrated_samples.csv").exists()
    assert (tmp_path / "reports" / "mount_isa" / "quality" / "quality_report.html").exists()
    assert (tmp_path / "processed" / "mount_isa" / "lineage_manifest.json").exists()


@pytest.mark.skipif(not (RAW / "geochemistry").exists(), reason="real raw data not downloaded")
def test_master_pipeline_with_database(tmp_path, monkeypatch):
    if postgis_engine() is None:
        pytest.skip("PostgreSQL with PostGIS not available")
    from geodata_pipeline.database.connection import database_url

    monkeypatch.setenv("GEODATA_DATABASE_URL",
                       database_url(os.environ.get("GEODATA_TEST_DB", "geodata_test"))
                       .render_as_string(hide_password=False))
    from geodata_pipeline.pipelines.master_pipeline import run_master

    keys = ["geochemistry", "mineral_occurrences", "province", "magnetics"]
    r = run_master(_cfg(tmp_path), use_db=True, offline=True, only_datasets=keys)
    assert r.status == "succeeded", r.error
    # second run is incremental: database tables unchanged
    r2 = run_master(_cfg(tmp_path), use_db=True, offline=True, only_datasets=keys)
    assert r2.status == "succeeded"
    import json

    latest = json.loads((tmp_path / "reports" / "mount_isa" / "latest_run.json").read_text())
    assert {d["status"] for d in latest["metrics"]["db_load"]["datasets"]} == {"unchanged"}
