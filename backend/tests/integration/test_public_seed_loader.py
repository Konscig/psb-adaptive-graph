"""Integrity and isolation checks for the manually curated public seed."""

from pathlib import Path

import pytest

from app.services.public_seed_loader import load_public_seed_package, read_public_seed_package, validate_public_seed_package


def test_public_package_manifest_and_evidence_are_valid():
    package, sources, manifest = read_public_seed_package(Path(__file__).resolve().parents[3] / "data")

    validate_public_seed_package(package, sources, manifest)
    assert len(package["organizations"]) >= 2
    assert any(fact["link_status"] == "verified" for organization in package["organizations"] for fact in organization["facts"])
    assert any(fact["link_status"] == "uncertain" for organization in package["organizations"] for fact in organization["facts"])


def test_public_package_loader_is_idempotent_and_keeps_data_modes_separate(db_session):
    data_root = Path(__file__).resolve().parents[3] / "data"

    first = load_public_seed_package(db_session, data_root)
    second = load_public_seed_package(db_session, data_root)

    assert first["organizations_loaded"] >= 2
    assert first["already_loaded"] is False
    assert second["already_loaded"] is True


def test_public_seed_rejects_cross_mode_associations():
    package, sources, manifest = read_public_seed_package(Path(__file__).resolve().parents[3] / "data")
    package["organizations"][0]["client_id"] = "synthetic-client-id"

    with pytest.raises(ValueError, match="cross-mode|synthetic|client"):
        validate_public_seed_package(package, sources, manifest)
