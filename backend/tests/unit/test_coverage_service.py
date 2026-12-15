from datetime import date

from sqlalchemy import select

from app.persistence.models import (
    ClientProductState,
    DataSnapshot,
    Product,
    ClientSnapshotProfile,
    SyntheticClient,
)
from app.services.synthetic_seed import generate_seed_package, load_seed_package
from app.services.coverage_service import calculate_coverage


def seeded_latest_snapshot(db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(
        select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30))
    )


def test_coverage_counts_known_states_unknown_and_disconnected_separately(db_session):
    snapshot = seeded_latest_snapshot(db_session)

    result = calculate_coverage(db_session, snapshot.snapshot_id, group_by=None)
    aggregate = result["aggregates"][0]

    assert aggregate == {
        "group": "Все клиенты",
        "present": 6,
        "absent": 4,
        "disconnected": 1,
        "unknown": 1,
        "not_observed": 0,
        "total": 12,
        "known_count": 11,
        "unknown_count": 1,
        "not_observed_count": 0,
        "observed_share": 6 / 11,
    }


def test_coverage_zero_known_denominator_has_no_share(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    dms = db_session.scalar(select(Product).where(Product.code == "NBS-DMS"))
    profiles = db_session.scalars(
        select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id)
    )
    for profile in profiles:
        state = db_session.scalar(
            select(ClientProductState).where(
                ClientProductState.profile_id == profile.profile_id,
                ClientProductState.product_id == dms.product_id,
            )
        )
        state.is_present = None
        state.disconnected_at = None
    db_session.flush()

    result = calculate_coverage(db_session, snapshot.snapshot_id, group_by=None)
    aggregate = result["aggregates"][0]

    assert aggregate["known_count"] == 0
    assert aggregate["unknown_count"] == 12
    assert aggregate["observed_share"] is None


def test_missing_product_state_is_not_observed_not_absent(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    dms = db_session.scalar(select(Product).where(Product.code == "NBS-DMS"))
    profile = db_session.scalar(
        select(ClientSnapshotProfile)
        .join(SyntheticClient, SyntheticClient.client_id == ClientSnapshotProfile.client_id)
        .where(
            ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id,
            SyntheticClient.source_client_id == "DEMO-001",
        )
    )
    state = db_session.scalar(
        select(ClientProductState).where(
            ClientProductState.profile_id == profile.profile_id,
            ClientProductState.product_id == dms.product_id,
        )
    )
    db_session.delete(state)
    db_session.flush()

    result = calculate_coverage(db_session, snapshot.snapshot_id, group_by=None)
    aggregate = result["aggregates"][0]

    assert aggregate["unknown_count"] == 1
    assert aggregate["not_observed_count"] == 1
    assert aggregate["absent"] == 3


def test_region_filter_canonicalization_and_unknown_exclusions(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    unknown_profile = db_session.scalar(
        select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id)
    )
    unknown_profile.region = None
    db_session.flush()
    allowed_regions = {"Северо-Западный", "Уральский"}
    filters = {"regional_centers": list(reversed(sorted(allowed_regions)))}

    result = calculate_coverage(db_session, snapshot.snapshot_id, filters=filters, group_by=None)
    expected = db_session.scalars(
        select(ClientSnapshotProfile).where(
            ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id,
            ClientSnapshotProfile.region.in_(allowed_regions),
        )
    )

    assert result["applied_filters"]["regional_centers"] == sorted(allowed_regions)
    assert result["aggregates"][0]["total"] == len(list(expected))
    assert result["excluded_by_unknown"]["region"] == 1
