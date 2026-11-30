from datetime import date

from sqlalchemy import select

from app.persistence.models import (
    ClientProductState,
    ClientSnapshotProfile,
    DataSnapshot,
    Product,
    SyntheticClient,
)
from app.services.synthetic_seed import generate_seed_package, load_seed_package
from app.services.comparison_service import create_comparison


def _snapshots(session):
    load_seed_package(session, generate_seed_package(seed=20261130))
    snapshots = list(session.scalars(select(DataSnapshot).order_by(DataSnapshot.snapshot_date)))
    assert [snapshot.snapshot_date for snapshot in snapshots] == [date(2026, 6, 30), date(2026, 11, 30)]
    return snapshots


def _profile(session, snapshot_id, source_client_id):
    return session.scalar(
        select(ClientSnapshotProfile)
        .join(SyntheticClient, SyntheticClient.client_id == ClientSnapshotProfile.client_id)
        .where(ClientSnapshotProfile.snapshot_id == snapshot_id)
        .where(SyntheticClient.source_client_id == source_client_id)
    )


def test_comparison_separates_snapshot_filter_and_dms_state_changes(db_session):
    left, right = _snapshots(db_session)
    dms = db_session.scalar(select(Product).where(Product.code == "NBS-DMS"))

    # Keep two common clients in the same filtered group, with one unknown-to-known transition.
    _profile(db_session, left.snapshot_id, "DEMO-002").region = "Сибирский"
    _profile(db_session, right.snapshot_id, "DEMO-002").region = "Сибирский"
    unknown_state = db_session.scalar(
        select(ClientProductState).where(
            ClientProductState.profile_id == _profile(db_session, right.snapshot_id, "DEMO-002").profile_id,
            ClientProductState.product_id == dms.product_id,
        )
    )
    unknown_state.is_present = True

    # These two changes alter filter membership, not snapshot membership.
    _profile(db_session, right.snapshot_id, "DEMO-001").region = "Северо-Западный"
    _profile(db_session, right.snapshot_id, "DEMO-006").region = "Сибирский"

    # Create one true addition and one true removal from the newer snapshot.
    added_client = SyntheticClient(source_client_id="DEMO-013", inn=None)
    db_session.add(added_client)
    db_session.flush()
    removed_profile = _profile(db_session, right.snapshot_id, "DEMO-004")
    removed_profile.client_id = added_client.client_id

    result = create_comparison(
        db_session,
        left.snapshot_id,
        right.snapshot_id,
        filters={"regional_centers": ["Сибирский"]},
    )

    changes = result["changes"]
    assert changes["snapshot_membership"]["added_clients"] == ["DEMO-013"]
    assert changes["snapshot_membership"]["removed_clients"] == ["DEMO-004"]
    assert changes["filter_membership"]["entered_clients"] == ["DEMO-006"]
    assert changes["filter_membership"]["exited_clients"] == ["DEMO-001"]
    assert "DEMO-006" not in changes["snapshot_membership"]["added_clients"]
    assert "DEMO-001" not in changes["snapshot_membership"]["removed_clients"]
    assert changes["dms_state"]["unknown_to_known_clients"] == ["DEMO-002"]
    assert {item["source_client_id"] for item in changes["dms_state"]["changed_clients"]} == {"DEMO-002", "DEMO-010"}
    assert result["applied_filters"] == {"regional_centers": ["Сибирский"], "match_unknown_attributes": False}
    assert result["input_snapshot_versions"] == [
        {"snapshot_id": str(left.snapshot_id), "snapshot_date": "2026-06-30", "version": 1},
        {"snapshot_id": str(right.snapshot_id), "snapshot_date": "2026-11-30", "version": 1},
    ]


def test_filter_entry_and_exit_are_not_data_creation_or_deletion(db_session):
    left, right = _snapshots(db_session)
    _profile(db_session, right.snapshot_id, "DEMO-001").region = "Северо-Западный"
    _profile(db_session, right.snapshot_id, "DEMO-006").region = "Сибирский"

    result = create_comparison(
        db_session,
        left.snapshot_id,
        right.snapshot_id,
        filters={"regional_centers": ["Сибирский"]},
    )

    changes = result["changes"]
    assert changes["filter_membership"]["entered_clients"] == ["DEMO-006"]
    assert changes["filter_membership"]["exited_clients"] == ["DEMO-001"]
    assert changes["snapshot_membership"]["added_count"] == 0
    assert changes["snapshot_membership"]["removed_count"] == 0


def test_comparison_applies_filter_even_when_value_exists_on_only_one_side(db_session):
    left, right = _snapshots(db_session)
    _profile(db_session, right.snapshot_id, "DEMO-001").region = "Новый регион"

    result = create_comparison(
        db_session,
        left.snapshot_id,
        right.snapshot_id,
        filters={"regional_centers": ["Новый регион"]},
    )

    changes = result["changes"]
    assert changes["filter_membership"]["entered_clients"] == ["DEMO-001"]
    assert changes["snapshot_membership"]["added_count"] == 0
    assert changes["snapshot_membership"]["removed_count"] == 0
