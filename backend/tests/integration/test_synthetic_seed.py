import json
import pytest

from app.services.synthetic_seed import (
    generate_seed_package,
    load_seed_package,
    package_manifest,
    validate_seed_package,
    write_seed_package,
)


def test_seed_generation_is_deterministic_and_has_two_versioned_snapshots():
    first = generate_seed_package(seed=20261130)
    second = generate_seed_package(seed=20261130)

    assert first == second
    assert first["generator_version"] == "1"
    assert first["data_mode"] == "synthetic"
    assert len(first["snapshots"]) == 2
    assert [item["version"] for item in first["snapshots"]] == [1, 1]
    assert all(len(item["clients"]) == 12 for item in first["snapshots"])
    assert package_manifest(first)["manifest_sha256"] == package_manifest(second)["manifest_sha256"]


def test_seed_uses_only_demo_identifiers_and_has_card_bundle_cases():
    package = generate_seed_package(seed=20261130)
    ids = {
        client["source_client_id"]
        for snapshot in package["snapshots"]
        for client in snapshot["clients"]
    }

    assert len(ids) == 12
    assert all(value.startswith("DEMO-") for value in ids)
    assert package["expected_cases"]["cards"] == {
        "A": "consider",
        "B": "consider",
        "C": "caution",
        "G": "insufficient_data",
    }
    assert package["expected_cases"]["bundle"] == {"D": "visible", "E": "suppressed"}
    assert package["expected_cases"]["export_results"]["E"]["is_suppressed"] is True
    assert package["expected_cases"]["export_results"]["G"]["verified_evidence_count"] == 0
    assert {client["dms_state"] for client in package["snapshots"][0]["clients"]} == {
        "present", "absent", "unknown", "disconnected"
    }
    assert {client["ns_state"] for client in package["snapshots"][0]["clients"]} == {
        "present", "absent", "unknown", "disconnected"
    }


def test_seed_loader_is_idempotent_and_creates_two_snapshots(db_session):
    package = generate_seed_package(seed=20261130)

    loaded = load_seed_package(db_session, package)
    repeated = load_seed_package(db_session, package)

    assert loaded["snapshots_loaded"] == 2
    assert loaded["already_loaded"] is False
    assert repeated["snapshots_loaded"] == 0
    assert repeated["already_loaded"] is True


def test_seed_files_and_manifest_validate_from_an_isolated_directory(tmp_path):
    package_path, manifest_path = write_seed_package(root=tmp_path, seed=42)
    package = json.loads(package_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    validate_seed_package(package, manifest)
    assert package_path.relative_to(tmp_path).as_posix() == "data/synthetic/v1/seed.json"
    assert manifest_path.relative_to(tmp_path).as_posix() == "data/manifests/v1/synthetic.json"
    package["expected_cases"]["cards"]["A"] = "incorrect"
    with pytest.raises(ValueError, match="manifest"):
        validate_seed_package(package, manifest)
