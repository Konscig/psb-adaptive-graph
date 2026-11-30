"""Deterministic, synthetic-only twelve-client demo package."""

import hashlib
import json
import random
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.data_mode import is_valid_synthetic_inn
from app.persistence.models import (
    ClientProductState,
    ClientSnapshotProfile,
    DataPackageVersion,
    DataSnapshot,
    DataSource,
    EvidenceItem,
    Product,
    ProductSnapshotState,
    SourceObservation,
    SyntheticClient,
)

GENERATOR_VERSION = "1"
PACKAGE_NAME = "psb-dms-synthetic-demo"
PACKAGE_VERSION = "1.0.0"
SNAPSHOT_DATES = ("2026-06-30", "2026-11-30")
_REGIONS = ("Северо-Западный", "Уральский", "Сибирский", "Центральный")
_SEGMENTS = ("малый", "средний", "крупный")
_ACTIVITIES = ("производство", "логистика", "ИТ-услуги", "торговля")


def generate_seed_package(*, seed: int = 20261130) -> dict[str, Any]:
    """Return the same synthetic fixture for the same seed."""
    rng = random.Random(seed)
    clients: list[dict[str, Any]] = []
    for index in range(1, 13):
        first_nine = f"{seed % 1000:03d}{index:06d}"
        inn_digits = first_nine + str(_inn_control_digit(first_nine))
        inn = f"DEMO-{inn_digits}"
        if not is_valid_synthetic_inn(inn):
            raise AssertionError("Synthetic INN generator produced an invalid checksum")
        clients.append(
            {
                "source_client_id": f"DEMO-{index:03d}",
                "inn": inn,
                "client_name": f"Синтетическая компания {index:02d}",
                "region": _REGIONS[(index + rng.randrange(len(_REGIONS))) % len(_REGIONS)],
                "segment": _SEGMENTS[(index + rng.randrange(len(_SEGMENTS))) % len(_SEGMENTS)],
                "city": ("Город-А", "Город-Б", "Город-В")[index % 3],
                "activity_type": _ACTIVITIES[(index + rng.randrange(len(_ACTIVITIES))) % len(_ACTIVITIES)],
                "employee_count": 125 if index == 1 else 60 + index * 37,
                "bank_product_context": ["synthetic-settlement-account"],
            }
        )

    snapshots: list[dict[str, Any]] = []
    for snapshot_index, snapshot_date in enumerate(SNAPSHOT_DATES):
        snapshot_clients: list[dict[str, Any]] = []
        for index, client in enumerate(clients, start=1):
            if snapshot_index == 0:
                dms = "absent" if index in {1, 3, 4} else ("unknown" if index == 2 else "present" if index <= 8 else "absent")
                ns = "present" if index in {1, 2, 3, 4, 5, 6, 7, 8} else "unknown" if index == 11 else "disconnected" if index == 12 else "absent"
            else:
                dms = "absent" if index in {1, 3, 4} else "unknown" if index == 2 else "present" if index <= 10 else "absent"
                ns = "present" if index in {1, 2, 3, 4, 5, 6, 7, 8, 9, 10} else "unknown" if index == 11 else "disconnected" if index == 12 else "absent"
            if index == 12:
                dms = "disconnected"
            row = {
                **client,
                "dms_state": dms,
                "ns_state": ns,
                "snapshot_date": snapshot_date,
            }
            if index == 12:
                row.update(
                    {
                        "dms_connected_at": "2024-01-10",
                        "dms_disconnected_at": "2026-06-15",
                        "ns_connected_at": "2024-01-10",
                        "ns_disconnected_at": "2026-06-15",
                    }
                )
            snapshot_clients.append(row)
        body = {"snapshot_date": snapshot_date, "version": 1, "clients": snapshot_clients}
        snapshot_hash = _sha256(_canonical_json(body))
        snapshots.append({**body, "content_sha256": snapshot_hash})

    return {
        "data_mode": "synthetic",
        "package_name": PACKAGE_NAME,
        "package_version": PACKAGE_VERSION,
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "snapshots": snapshots,
        "expected_cases": {
            "cards": {"A": "consider", "B": "consider", "C": "caution", "G": "insufficient_data"},
            "bundle": {"D": "visible", "E": "suppressed"},
            "inputs": {
                "A": {"source_client_id": "DEMO-001", "dms_state": "absent", "employee_count": 125},
                "B": {"source_client_id": "DEMO-002", "dms_state": "unknown"},
                "C": {"source_client_id": "DEMO-003", "conflicting_employee_counts": [171, 189]},
                "G": {"source_client_id": "DEMO-004", "evidence_link_status": "unlinked"},
                "D": {"snapshot_date": SNAPSHOT_DATES[1], "joint_count": 6, "low_n": 5},
                "E": {"snapshot_date": SNAPSHOT_DATES[0], "joint_count": 4, "low_n": 5},
            },
            "export_results": {
                "A": {
                    "card_status": "consider",
                    "dms_state": "absent",
                    "facts": ["employee_count"],
                    "information_gaps": ["official_employee_count", "other_insurer_dms"],
                },
                "B": {
                    "card_status": "consider",
                    "dms_state": "unknown",
                    "facts": ["employee_count"],
                    "information_gaps": ["check_dms_presence"],
                },
                "C": {
                    "card_status": "caution",
                    "dms_state": "absent",
                    "conflicting_employee_counts": [171, 189],
                },
                "G": {
                    "card_status": "insufficient_data",
                    "dms_state": "unknown",
                    "verified_evidence_count": 0,
                },
                "D": {
                    "data_mode": "synthetic",
                    "joint_count": 6,
                    "low_n": 5,
                    "is_suppressed": False,
                },
                "E": {
                    "data_mode": "synthetic",
                    "joint_count": 4,
                    "low_n": 5,
                    "is_suppressed": True,
                    "reason": "LOW_SAMPLE_SIZE",
                },
            },
        },
    }


def package_manifest(package: dict[str, Any]) -> dict[str, Any]:
    """Build a small integrity manifest without embedding source contents."""
    snapshot_entries = [
        {
            "snapshot_date": snapshot["snapshot_date"],
            "version": snapshot["version"],
            "client_count": len(snapshot["clients"]),
            "content_sha256": snapshot["content_sha256"],
        }
        for snapshot in package["snapshots"]
    ]
    manifest = {
        "manifest_version": "1",
        "data_mode": "synthetic",
        "package_name": package["package_name"],
        "package_version": package["package_version"],
        "generator_version": package["generator_version"],
        "seed": package["seed"],
        "snapshots": snapshot_entries,
        "expected_cases_sha256": _sha256(_canonical_json(package.get("expected_cases", {}))),
    }
    return {**manifest, "manifest_sha256": _sha256(_canonical_json(manifest))}


def write_seed_package(*, root: Path | None = None, seed: int = 20261130) -> tuple[Path, Path]:
    """Write the deterministic data payload and its separate mode manifest."""
    project_root = root or Path(__file__).resolve().parents[3]
    package = generate_seed_package(seed=seed)
    package_path = project_root / "data" / "synthetic" / "v1" / "seed.json"
    manifest_path = project_root / "data" / "manifests" / "v1" / "synthetic.json"
    package_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    package_path.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_path.write_text(json.dumps(package_manifest(package), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return package_path, manifest_path


def validate_seed_package(package: dict[str, Any], manifest: dict[str, Any]) -> None:
    """Raise ValueError if the payload or manifest is inconsistent."""
    if package.get("data_mode") != "synthetic" or manifest.get("data_mode") != "synthetic":
        raise ValueError("Synthetic seed manifest has the wrong data mode")
    if manifest != package_manifest(package):
        raise ValueError("Synthetic seed manifest hash or contents do not match")
    dates: set[str] = set()
    for snapshot in package.get("snapshots", []):
        snapshot_date = snapshot.get("snapshot_date")
        if snapshot_date in dates:
            raise ValueError("Seed package has duplicate snapshot dates")
        dates.add(snapshot_date)
        if snapshot.get("version") != 1 or len(snapshot.get("clients", [])) != 12:
            raise ValueError("Each synthetic seed snapshot must contain twelve clients at version one")
        body = {key: snapshot[key] for key in ("snapshot_date", "version", "clients")}
        if _sha256(_canonical_json(body)) != snapshot.get("content_sha256"):
            raise ValueError("Synthetic snapshot content hash does not match")
        for client in snapshot["clients"]:
            if not str(client.get("source_client_id", "")).startswith("DEMO-"):
                raise ValueError("Seed client IDs must use the synthetic DEMO- prefix")
            if not is_valid_synthetic_inn(client.get("inn")):
                raise ValueError("Seed contains an invalid synthetic INN")
            for prefix in ("dms", "ns"):
                if client.get(f"{prefix}_state") == "disconnected":
                    disconnected_at = client.get(f"{prefix}_disconnected_at")
                    if not disconnected_at:
                        raise ValueError("Disconnected seed state must retain its disconnection date")
                    if client.get(f"{prefix}_connected_at") and disconnected_at < client[f"{prefix}_connected_at"]:
                        raise ValueError("Seed disconnection date precedes its connection date")
    if len(dates) != 2:
        raise ValueError("Seed package must contain two snapshots")


def load_seed_package(session: Session, package: dict[str, Any]) -> dict[str, object]:
    """Insert a validated package into the database once, in synthetic mode."""
    manifest = package_manifest(package)
    validate_seed_package(package, manifest)
    existing = session.scalar(
        select(DataPackageVersion).where(
            DataPackageVersion.package_name == package["package_name"],
            DataPackageVersion.version == package["package_version"],
        )
    )
    if existing is not None:
        if existing.manifest_sha256 != manifest["manifest_sha256"]:
            raise ValueError("A different package already uses this package version")
        return {"package_id": str(existing.package_id), "snapshots_loaded": 0, "already_loaded": True}

    package_record = DataPackageVersion(
        package_name=package["package_name"],
        version=package["package_version"],
        data_mode="synthetic",
        generator_version=package["generator_version"],
        seed=package["seed"],
        manifest_sha256=manifest["manifest_sha256"],
        manifest_json=manifest,
    )
    session.add(package_record)
    session.flush()
    products = _ensure_products(session)

    for snapshot_data in package["snapshots"]:
        snapshot_date = date.fromisoformat(snapshot_data["snapshot_date"])
        snapshot = DataSnapshot(
            snapshot_date=snapshot_date,
            version=1,
            package_id=package_record.package_id,
            source_kind="seed_package",
            source_filename=None,
            content_sha256=snapshot_data["content_sha256"],
            confirmed_by_demo_role="system_seed",
            confirmed_at=datetime.now(UTC),
            change_set_json={"generator_version": package["generator_version"], "seed": package["seed"]},
        )
        session.add(snapshot)
        session.flush()
        for product in products.values():
            session.add(
                ProductSnapshotState(
                    snapshot_id=snapshot.snapshot_id,
                    product_id=product.product_id,
                    source_status="catalogued",
                )
            )
        source = DataSource(
            package_id=package_record.package_id,
            data_mode="synthetic",
            source_name=f"Synthetic seed {package['package_version']} / {snapshot_date.isoformat()}",
            source_sha256=snapshot_data["content_sha256"],
            metadata_json={"generator_version": package["generator_version"], "seed": package["seed"]},
        )
        session.add(source)
        session.flush()
        for client_data in snapshot_data["clients"]:
            client = session.scalar(
                select(SyntheticClient).where(SyntheticClient.source_client_id == client_data["source_client_id"])
            )
            if client is None:
                client = SyntheticClient(
                    source_client_id=client_data["source_client_id"],
                    inn=client_data["inn"],
                )
                session.add(client)
                session.flush()
            profile = ClientSnapshotProfile(
                snapshot_id=snapshot.snapshot_id,
                client_id=client.client_id,
                display_name=client_data["client_name"],
                region=client_data.get("region"),
                segment=client_data.get("segment"),
                city=client_data.get("city"),
                activity_type=client_data.get("activity_type"),
                employee_count=client_data.get("employee_count"),
                attributes_json={"bank_product_context": client_data.get("bank_product_context", [])},
            )
            session.add(profile)
            session.flush()
            observation = SourceObservation(
                source_id=source.source_id,
                data_mode="synthetic",
                locator=f"seed:{snapshot_date.isoformat()}:{client_data['source_client_id']}",
                observed_at=datetime.now(UTC),
                as_of_date=snapshot_date,
                source_sha256=snapshot_data["content_sha256"],
                metadata_json={"source_client_id": client_data["source_client_id"]},
            )
            session.add(observation)
            session.flush()
            for code, state in (("NBS-DMS", client_data["dms_state"]), ("NBS-NS", client_data["ns_state"])):
                state_value = _persisted_state(state)
                prefix = "dms" if code == "NBS-DMS" else "ns"
                session.add(
                    ClientProductState(
                        profile_id=profile.profile_id,
                        product_id=products[code].product_id,
                        is_present=state_value,
                        connected_at=date.fromisoformat(client_data[f"{prefix}_connected_at"]) if client_data.get(f"{prefix}_connected_at") else None,
                        disconnected_at=date.fromisoformat(client_data[f"{prefix}_disconnected_at"]) if client_data.get(f"{prefix}_disconnected_at") else None,
                        source_observation_id=observation.observation_id,
                        data_mode="synthetic",
                    )
                )
            _add_case_evidence(session, profile.profile_id, observation.observation_id, client_data, snapshot_date)
    session.commit()
    return {"package_id": str(package_record.package_id), "snapshots_loaded": len(package["snapshots"]), "already_loaded": False}


def _add_case_evidence(
    session: Session,
    profile_id,
    observation_id,
    client: dict[str, Any],
    snapshot_date: date,
) -> None:
    client_id = client["source_client_id"]
    excerpts: list[tuple[str, int, str]] = []
    link_status = "verified"
    if client_id == "DEMO-001":
        excerpts.append(("employee_count", 125, "Численность в синтетической записи: 125 сотрудников."))
    elif client_id == "DEMO-002":
        excerpts.append(("employee_count", client["employee_count"], f"Численность в синтетической записи: {client['employee_count']} сотрудников."))
    elif client_id == "DEMO-003":
        excerpts.extend(
            [
                ("employee_count", 171, "Источник A в synthetic fixture: 171 сотрудник."),
                ("employee_count", 189, "Источник B в synthetic fixture: 189 сотрудников."),
            ]
        )
    elif client_id == "DEMO-004":
        link_status = "unlinked"
        excerpts.append(("employee_count", client["employee_count"], "Несвязанное синтетическое сведение о численности."))
    for fact_kind, fact_value, excerpt in excerpts:
        excerpt_hash = _sha256(excerpt.encode("utf-8"))
        session.add(
            EvidenceItem(
                profile_id=profile_id,
                source_observation_id=observation_id,
                data_mode="synthetic",
                evidence_kind=fact_kind,
                exact_excerpt=excerpt,
                locator=f"synthetic-row:{client_id}",
                as_of_date=snapshot_date,
                observed_at=datetime.now(UTC),
                link_status=link_status,
                link_basis="synthetic fixture row" if link_status == "verified" else "ambiguous synthetic fixture link",
                excerpt_sha256=excerpt_hash,
                metadata_json={"fact_value": fact_value},
            )
        )


def _ensure_products(session: Session) -> dict[str, Product]:
    specifications = (
        ("NBS-DMS", "nbs", "ДМС", "DMS"),
        ("NBS-NS", "nbs", "Несчастные случаи", "NS"),
        ("BANK-CONTEXT-SETTLEMENT", "bank", "Расчетный счет (контекст)", None),
    )
    result: dict[str, Product] = {}
    for code, kind, name, subtype in specifications:
        product = session.scalar(select(Product).where(Product.code == code))
        if product is None:
            product = Product(code=code, product_kind=kind, name=name, subtype=subtype)
            session.add(product)
            session.flush()
        result[code] = product
    return result


def _persisted_state(value: str) -> bool | None:
    if value == "present":
        return True
    if value in {"absent", "disconnected"}:
        return False
    return None


def _inn_control_digit(first_nine: str) -> int:
    weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    return (sum(int(digit) * weight for digit, weight in zip(first_nine, weights, strict=True)) % 11) % 10


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()
