"""Validate and load the separately versioned, manually curated public seed."""

from datetime import UTC, date, datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import DataPackageVersion, DataSource, PublicEvidenceItem, PublicOrganization, SourceObservation

PUBLIC_PACKAGE_PATH = Path("public") / "v1"
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_DIGIT_INN_PATTERN = re.compile(r"^\d{10}$")
_CROSS_MODE_KEYS = frozenset(
    {
        "client_id",
        "source_client_id",
        "synthetic_client_id",
        "dms_status",
        "ns_status",
        "bank_client_status",
        "recommendation",
    }
)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_public_manifest(package: dict[str, Any], sources: dict[str, Any]) -> dict[str, Any]:
    """Create the mode-specific manifest using canonical payload hashes."""
    body = {
        "manifest_version": "1",
        "data_mode": "public",
        "package_name": package["package_name"],
        "package_version": package["package_version"],
        "generated_on": "2026-11-30",
        "files": {
            "organizations.json": sha256_text(canonical_json(package)),
            "sources.json": sha256_text(canonical_json(sources)),
        },
    }
    return {**body, "manifest_sha256": sha256_text(canonical_json(body))}


def read_public_seed_package(data_root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Read the three public package documents without contacting its sources."""
    package_dir = data_root / PUBLIC_PACKAGE_PATH
    try:
        package = json.loads((package_dir / "organizations.json").read_text(encoding="utf-8"))
        sources = json.loads((package_dir / "sources.json").read_text(encoding="utf-8"))
        manifest = json.loads((package_dir / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Public seed package could not be read: {exc}") from exc
    return package, sources, manifest


def validate_public_seed_package(
    package: dict[str, Any],
    sources_document: dict[str, Any],
    manifest: dict[str, Any],
) -> None:
    """Raise ValueError if mode boundaries, provenance, or hashes are invalid."""
    if package.get("data_mode") != "public" or sources_document.get("data_mode") != "public" or manifest.get("data_mode") != "public":
        raise ValueError("Public package documents must all use data_mode=public")
    if not isinstance(package.get("organizations"), list) or len(package["organizations"]) < 2:
        raise ValueError("Public package must contain at least two organizations")
    sources = sources_document.get("sources")
    if not isinstance(sources, list) or not sources:
        raise ValueError("Public package must contain at least one source")
    sources_by_id: dict[str, dict[str, Any]] = {}
    observations_by_id: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for source in sources:
        source_id = source.get("source_id")
        source_hash = source.get("source_sha256")
        if not source_id or source_id in sources_by_id or not _SHA256_PATTERN.fullmatch(str(source_hash or "")):
            raise ValueError("Public source ID or source hash is missing, duplicated, or malformed")
        if not str(source.get("canonical_url", "")).startswith("https://"):
            raise ValueError("Public sources must have an official HTTPS source URL")
        terms = source.get("checked_usage_terms") or {}
        if not terms.get("url") or not terms.get("checked_on") or not terms.get("summary"):
            raise ValueError("Public source usage terms must be checked and documented")
        sources_by_id[source_id] = source
        for observation in source.get("observations", []):
            observation_id = observation.get("observation_id")
            if not observation_id or observation_id in observations_by_id:
                raise ValueError("Public observation IDs must be present and unique")
            if observation.get("data_mode") != "public":
                raise ValueError("Public observation has a non-public data mode")
            if observation.get("source_sha256") != source_hash:
                raise ValueError("Public observation source hash does not match its source")
            if not _SHA256_PATTERN.fullmatch(str(observation.get("excerpt_sha256", ""))):
                raise ValueError("Public observation excerpt hash is malformed")
            date.fromisoformat(observation["as_of_date"])
            datetime.fromisoformat(observation["observed_at"].replace("Z", "+00:00"))
            observations_by_id[observation_id] = (source, observation)

    org_inns: set[str] = set()
    verified_count = 0
    uncertain_count = 0
    for organization in package["organizations"]:
        _reject_cross_mode_keys(organization)
        inn = str(organization.get("inn", ""))
        if not _DIGIT_INN_PATTERN.fullmatch(inn) or inn in org_inns:
            raise ValueError("Public legal-entity INNs must be unique 10-digit identifiers")
        org_inns.add(inn)
        if not organization.get("legal_name"):
            raise ValueError("Every public organization must have a legal name")
        facts = organization.get("facts")
        if not isinstance(facts, list):
            raise ValueError("Public organization facts must be a list")
        for fact in facts:
            _reject_cross_mode_keys(fact)
            if fact.get("source_id") not in sources_by_id:
                raise ValueError("Public fact references a missing public source")
            observation_entry = observations_by_id.get(fact.get("observation_id"))
            if observation_entry is None or observation_entry[0]["source_id"] != fact["source_id"]:
                raise ValueError("Public fact references a missing or mismatched public observation")
            source, observation = observation_entry
            excerpt = fact.get("exact_excerpt")
            excerpt_hash = sha256_text(excerpt) if isinstance(excerpt, str) else ""
            if not excerpt or len(excerpt) > 4000 or excerpt_hash != fact.get("excerpt_sha256"):
                raise ValueError("Public fact excerpt is missing or its SHA-256 does not match")
            if excerpt_hash != observation.get("excerpt_sha256"):
                raise ValueError("Public fact excerpt hash does not match its source observation")
            if fact.get("source_sha256") != source["source_sha256"]:
                raise ValueError("Public fact source hash does not match its public source")
            if fact.get("link_status") not in {"verified", "uncertain"}:
                raise ValueError("Public fact link status must be verified or uncertain")
            if not fact.get("link_basis"):
                raise ValueError("Public fact must explain its link basis")
            if date.fromisoformat(fact["as_of_date"]) != date.fromisoformat(observation["as_of_date"]):
                raise ValueError("Public fact date does not match its source observation")
            if fact.get("observed_at") != observation["observed_at"][:10]:
                raise ValueError("Public fact observation date does not match its source observation")
            if fact["link_status"] == "verified":
                verified_count += 1
                if inn not in excerpt:
                    raise ValueError("Verified public facts must be linked by exact legal INN")
            else:
                uncertain_count += 1
    if not verified_count or not uncertain_count:
        raise ValueError("Public package must include both verified and uncertain examples")

    if manifest.get("manifest_version") != "1":
        raise ValueError("Unsupported public manifest version")
    expected_manifest = create_public_manifest(package, sources_document)
    if manifest != expected_manifest:
        raise ValueError("Public package manifest or payload hashes do not match")


def _reject_cross_mode_keys(value: Any) -> None:
    if isinstance(value, dict):
        forbidden = _CROSS_MODE_KEYS.intersection(value)
        if forbidden:
            names = ", ".join(sorted(forbidden))
            raise ValueError(f"Public seed contains forbidden synthetic/client fields: {names}")
        for child in value.values():
            _reject_cross_mode_keys(child)
    elif isinstance(value, list):
        for child in value:
            _reject_cross_mode_keys(child)


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def load_public_seed_package(session: Session, data_root: Path) -> dict[str, object]:
    """Load public organizations and provenance once, without creating clients."""
    package, sources_document, manifest = read_public_seed_package(data_root)
    validate_public_seed_package(package, sources_document, manifest)
    existing = session.scalar(
        select(DataPackageVersion).where(
            DataPackageVersion.package_name == package["package_name"],
            DataPackageVersion.version == package["package_version"],
        )
    )
    if existing is not None:
        if existing.manifest_sha256 != manifest["manifest_sha256"] or existing.data_mode != "public":
            raise ValueError("A different package already uses this public package version")
        return {"package_id": str(existing.package_id), "organizations_loaded": 0, "already_loaded": True}

    package_record = DataPackageVersion(
        package_name=package["package_name"],
        version=package["package_version"],
        data_mode="public",
        manifest_sha256=manifest["manifest_sha256"],
        manifest_json=manifest,
    )
    session.add(package_record)
    session.flush()

    source_records: dict[str, DataSource] = {}
    observation_records: dict[str, SourceObservation] = {}
    for source_data in sources_document["sources"]:
        source = DataSource(
            package_id=package_record.package_id,
            data_mode="public",
            source_name=source_data["source_name"],
            canonical_url=source_data["canonical_url"],
            usage_note=source_data["usage_note"],
            source_sha256=source_data["source_sha256"],
            metadata_json={
                "download_url": source_data.get("download_url"),
                "owner": source_data.get("owner"),
                "checked_usage_terms": source_data["checked_usage_terms"],
            },
        )
        session.add(source)
        session.flush()
        source_records[source_data["source_id"]] = source
        for observation_data in source_data["observations"]:
            observation = SourceObservation(
                source_id=source.source_id,
                data_mode="public",
                locator=observation_data["locator"],
                observed_at=_parse_datetime(observation_data["observed_at"]),
                as_of_date=date.fromisoformat(observation_data["as_of_date"]),
                excerpt_sha256=observation_data["excerpt_sha256"],
                source_sha256=observation_data["source_sha256"],
                metadata_json={"source_id": source_data["source_id"]},
            )
            session.add(observation)
            session.flush()
            observation_records[observation_data["observation_id"]] = observation

    organizations_loaded = 0
    for organization_data in package["organizations"]:
        organization = session.scalar(
            select(PublicOrganization).where(PublicOrganization.inn == organization_data["inn"])
        )
        if organization is None:
            organization = PublicOrganization(
                inn=organization_data["inn"],
                legal_name=organization_data["legal_name"],
                ogrn=organization_data.get("ogrn"),
                registry_status=organization_data.get("registry_status"),
                region=organization_data.get("region"),
            )
            session.add(organization)
            session.flush()
        elif organization.legal_name != organization_data["legal_name"]:
            raise ValueError("Existing public organization has a conflicting legal name for this INN")
        organizations_loaded += 1
        for fact in organization_data["facts"]:
            observation = observation_records[fact["observation_id"]]
            source = source_records[fact["source_id"]]
            session.add(
                PublicEvidenceItem(
                    organization_id=organization.organization_id,
                    source_observation_id=observation.observation_id,
                    data_mode="public",
                    fact_kind=fact["fact_kind"],
                    fact_value=fact["fact_value"],
                    exact_excerpt=fact["exact_excerpt"],
                    locator=fact["locator"],
                    as_of_date=date.fromisoformat(fact["as_of_date"]),
                    reporting_period=fact.get("reporting_period"),
                    observed_at=_parse_datetime(fact["observed_at"]),
                    link_status=fact["link_status"],
                    link_basis=fact["link_basis"],
                    source_sha256=source.source_sha256,
                    excerpt_sha256=fact["excerpt_sha256"],
                    usage_note=fact.get("usage_note"),
                )
            )
    session.commit()
    return {
        "package_id": str(package_record.package_id),
        "organizations_loaded": organizations_loaded,
        "already_loaded": False,
    }
