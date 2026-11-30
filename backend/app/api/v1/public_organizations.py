"""Read-only endpoints for the isolated public organization seed."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.persistence.models import DataSource, PublicEvidenceItem, PublicOrganization, SourceObservation

router = APIRouter(prefix="/api/v1/public-organizations", tags=["public organizations"])
_UNKNOWN_GAPS = ["bank_client_status", "dms_status", "ns_status"]


def _serialize_organization(organization: PublicOrganization) -> dict[str, object]:
    return {
        "organization_id": str(organization.organization_id),
        "data_mode": "public",
        "inn": organization.inn,
        "legal_name": organization.legal_name,
        "ogrn": organization.ogrn,
        "registry_status": organization.registry_status or "unknown",
        "region": organization.region or "unknown",
        "bank_client_status": "unknown",
        "dms_status": "unknown",
        "ns_status": "unknown",
    }


def _serialize_fact(evidence: PublicEvidenceItem, observation: SourceObservation, source: DataSource) -> dict[str, object]:
    metadata = source.metadata_json or {}
    return {
        "public_evidence_id": str(evidence.public_evidence_id),
        "fact_kind": evidence.fact_kind,
        "fact_value": evidence.fact_value,
        "link_status": evidence.link_status,
        "link_basis": evidence.link_basis,
        "exact_excerpt": evidence.exact_excerpt,
        "locator": evidence.locator or observation.locator,
        "as_of_date": evidence.as_of_date.isoformat() if evidence.as_of_date else None,
        "reporting_period": evidence.reporting_period,
        "observed_at": (evidence.observed_at or observation.observed_at).isoformat() if evidence.observed_at or observation.observed_at else None,
        "source_sha256": evidence.source_sha256,
        "excerpt_sha256": evidence.excerpt_sha256,
        "usage_note": evidence.usage_note,
        "source": {
            "source_name": source.source_name,
            "canonical_url": source.canonical_url,
            "download_url": metadata.get("download_url"),
            "usage_note": source.usage_note,
            "checked_usage_terms": metadata.get("checked_usage_terms"),
            "source_sha256": source.source_sha256,
        },
    }


@router.get("")
def list_public_organizations(
    q: str = Query(default="", max_length=200),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    query = select(PublicOrganization)
    search_term = q.strip().casefold()
    if search_term:
        query = query.where(
            func.lower(PublicOrganization.inn).contains(search_term)
            | func.lower(PublicOrganization.legal_name).contains(search_term)
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    organizations = session.scalars(
        query.order_by(PublicOrganization.legal_name, PublicOrganization.inn)
        .offset((page - 1) * limit)
        .limit(limit)
    )
    return {
        "items": [_serialize_organization(organization) for organization in organizations],
        "page": page,
        "limit": limit,
        "total": total,
    }


@router.get("/{organization_id}")
def read_public_organization(organization_id: UUID, session: Session = Depends(get_session)):
    organization = session.get(PublicOrganization, organization_id)
    if organization is None:
        raise HTTPException(status_code=404, detail={"code": "PUBLIC_ORGANIZATION_NOT_FOUND", "message": "Public organization was not found"})
    evidence_rows = session.execute(
        select(PublicEvidenceItem, SourceObservation, DataSource)
        .join(
            SourceObservation,
            (PublicEvidenceItem.source_observation_id == SourceObservation.observation_id)
            & (PublicEvidenceItem.data_mode == SourceObservation.data_mode),
        )
        .join(
            DataSource,
            (SourceObservation.source_id == DataSource.source_id)
            & (SourceObservation.data_mode == DataSource.data_mode),
        )
        .where(
            PublicEvidenceItem.organization_id == organization_id,
            PublicEvidenceItem.data_mode == "public",
            SourceObservation.data_mode == "public",
            DataSource.data_mode == "public",
        )
        .order_by(PublicEvidenceItem.fact_kind, PublicEvidenceItem.public_evidence_id)
    ).all()
    serialized = [_serialize_fact(evidence, observation, source) for evidence, observation, source in evidence_rows]
    return {
        **_serialize_organization(organization),
        "verified_facts": [fact for fact in serialized if fact["link_status"] == "verified"],
        "uncertain_material": [fact for fact in serialized if fact["link_status"] == "uncertain"],
        "gaps": _UNKNOWN_GAPS,
    }
