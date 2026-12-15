from datetime import date
from uuid import UUID

import pytest
from sqlalchemy import select

from app.persistence.models import AnalysisRun, BundleAnalysis, DataSnapshot
from app.services.bundle_analysis_service import BundleAnalysisError, create_bundle_analysis
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def load_snapshot(db_session, snapshot_date):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(select(DataSnapshot).where(DataSnapshot.snapshot_date == date.fromisoformat(snapshot_date)))


def test_bundle_uses_product_specific_known_denominators_and_exposes_synthetic_result(db_session):
    snapshot = load_snapshot(db_session, "2026-11-30")

    result = create_bundle_analysis(db_session, snapshot.snapshot_id, low_n=5)

    assert result["data_mode"] == "synthetic"
    assert result["product_pair"] == ["NBS-DMS", "NBS-NS"]
    assert result["joint_count"] == 6
    assert result["dms_known_count"] == 11
    assert result["ns_known_count"] == 11
    assert result["total_count"] == 12
    assert result["unknown_counts"] == {"dms": 1, "ns": 1}
    assert result["share_of_dms_group"] == pytest.approx(6 / 11)
    assert result["share_of_ns_group"] == pytest.approx(6 / 11)
    assert result["displayed_joint_count"] == 6
    assert result["is_suppressed"] is False
    assert "purchase" not in str(result).lower()


def test_bundle_suppresses_only_joint_aggregate_below_low_n(db_session):
    snapshot = load_snapshot(db_session, "2026-06-30")

    result = create_bundle_analysis(db_session, snapshot.snapshot_id, low_n=5)

    assert result["joint_count"] == 4
    assert result["dms_known_count"] == 11
    assert result["ns_known_count"] == 11
    assert result["unknown_counts"] == {"dms": 1, "ns": 1}
    assert result["is_suppressed"] is True
    assert result["displayed_joint_count"] is None
    assert result["reason"] == "LOW_SAMPLE_SIZE"


def test_bundle_accepts_low_n_one_and_rejects_zero(db_session):
    snapshot = load_snapshot(db_session, "2026-11-30")

    assert create_bundle_analysis(db_session, snapshot.snapshot_id, low_n=1)["is_suppressed"] is False
    with pytest.raises(BundleAnalysisError, match="low_n"):
        create_bundle_analysis(db_session, snapshot.snapshot_id, low_n=0)


def test_each_bundle_run_persists_low_n_result_and_filter_history(db_session):
    snapshot = load_snapshot(db_session, "2026-11-30")

    low = create_bundle_analysis(db_session, snapshot.snapshot_id, low_n=7)
    high = create_bundle_analysis(db_session, snapshot.snapshot_id, low_n=6)

    assert low["run_id"] != high["run_id"]
    assert low["is_suppressed"] is True
    assert high["is_suppressed"] is False
    saved = db_session.get(BundleAnalysis, UUID(high["run_id"]))
    saved_run = db_session.get(AnalysisRun, UUID(high["run_id"]))
    assert saved.low_n == 6
    assert saved_run.low_n == 6
    assert saved_run.filters_hash == high["filters_hash"]
