"""Contract tests for the read-only public facts boundary."""

from datetime import UTC, date, datetime
import socket
import pytest

from app.persistence.models import DataSource, PublicEvidenceItem, PublicOrganization, SourceObservation

LOCAL_HEADERS = {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


@pytest.fixture
def public_organizations(db_session):
    source_hash = "a" * 64
    source = DataSource(
        data_mode="public",
        source_name="Official open data fixture",
        canonical_url="https://example.invalid/open-data",
        usage_note="Fixture only",
        source_sha256=source_hash,
        metadata_json={},
    )
    db_session.add(source)
    db_session.flush()
    verified_observation = SourceObservation(
        source_id=source.source_id,
        data_mode="public",
        locator="fixture:verified",
        observed_at=datetime(2026, 11, 30, tzinfo=UTC),
        as_of_date=date(2025, 12, 31),
        excerpt_sha256="b" * 64,
        source_sha256=source_hash,
        metadata_json={},
    )
    uncertain_observation = SourceObservation(
        source_id=source.source_id,
        data_mode="public",
        locator="fixture:uncertain",
        observed_at=datetime(2026, 11, 30, tzinfo=UTC),
        as_of_date=date(2025, 12, 31),
        excerpt_sha256="c" * 64,
        source_sha256=source_hash,
        metadata_json={},
    )
    first = PublicOrganization(inn="3528139768", legal_name='ООО "АЛЬТЕРНАТИВА"')
    second = PublicOrganization(inn="1109008063", legal_name='ООО "АЛЬТЕРНАТИВА"')
    db_session.add_all([first, second, verified_observation, uncertain_observation])
    db_session.flush()
    db_session.add_all(
        [
            PublicEvidenceItem(
                organization_id=first.organization_id,
                source_observation_id=verified_observation.observation_id,
                data_mode="public",
                fact_kind="average_employee_count",
                fact_value={"count": 1, "unit": "employees"},
                exact_excerpt="<СведССЧР КолРаб=\"1\"/>",
                locator="fixture:verified#employee-count",
                as_of_date=date(2025, 12, 31),
                reporting_period="2025",
                observed_at=datetime(2026, 11, 30, tzinfo=UTC),
                link_status="verified",
                link_basis="Exact legal INN match",
                source_sha256=source_hash,
                excerpt_sha256="b" * 64,
                usage_note="Fixture only",
            ),
            PublicEvidenceItem(
                organization_id=first.organization_id,
                source_observation_id=uncertain_observation.observation_id,
                data_mode="public",
                fact_kind="possible_name_match",
                fact_value={"candidate_name": 'ООО "АЛЬТЕРНАТИВА"'},
                exact_excerpt="<СведНП НаимОрг=\"ООО АЛЬТЕРНАТИВА\"/>",
                locator="fixture:uncertain#name-only",
                as_of_date=date(2025, 12, 31),
                reporting_period="2025",
                observed_at=datetime(2026, 11, 30, tzinfo=UTC),
                link_status="uncertain",
                link_basis="Same name, different INN; entity match is not established",
                source_sha256=source_hash,
                excerpt_sha256="c" * 64,
                usage_note="Fixture only",
            ),
        ]
    )
    db_session.commit()
    return first.organization_id, second.organization_id


def test_public_organization_list_is_read_only_and_keeps_business_statuses_unknown(api_client, public_organizations):
    response = api_client.get("/api/v1/public-organizations", headers={"host": "127.0.0.1"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert {item["inn"] for item in payload["items"]} == {"3528139768", "1109008063"}
    for item in payload["items"]:
        assert item["data_mode"] == "public"
        assert item["bank_client_status"] == "unknown"
        assert item["dms_status"] == "unknown"
        assert item["ns_status"] == "unknown"
        assert "client_id" not in item
    assert "client_id" not in PublicOrganization.__table__.columns
    assert all(foreign_key.column.table.name != "synthetic_clients" for foreign_key in PublicOrganization.__table__.foreign_keys)


def test_detail_separates_verified_facts_uncertain_material_provenance_and_gaps(api_client, public_organizations):
    organization_id, _ = public_organizations
    response = api_client.get(f"/api/v1/public-organizations/{organization_id}", headers={"host": "127.0.0.1"})

    assert response.status_code == 200
    payload = response.json()
    assert [fact["fact_kind"] for fact in payload["verified_facts"]] == ["average_employee_count"]
    assert [fact["fact_kind"] for fact in payload["uncertain_material"]] == ["possible_name_match"]
    assert payload["verified_facts"][0]["source"]["canonical_url"] == "https://example.invalid/open-data"
    assert payload["verified_facts"][0]["exact_excerpt"]
    assert payload["gaps"] == ["bank_client_status", "dms_status", "ns_status"]
    assert payload["bank_client_status"] == payload["dms_status"] == payload["ns_status"] == "unknown"
    assert "client_id" not in payload


def test_public_mode_has_no_write_card_feedback_export_or_ai_routes(api_client, public_organizations):
    organization_id, _ = public_organizations
    unsupported_requests = [
        ("post", "/api/v1/public-organizations"),
        ("patch", f"/api/v1/public-organizations/{organization_id}"),
        ("delete", f"/api/v1/public-organizations/{organization_id}"),
        ("get", f"/api/v1/public-organizations/{organization_id}/cards"),
        ("post", f"/api/v1/public-organizations/{organization_id}/feedback"),
        ("post", f"/api/v1/public-organizations/{organization_id}/export"),
        ("post", f"/api/v1/public-organizations/{organization_id}/ai"),
    ]

    for method, path in unsupported_requests:
        response = getattr(api_client, method)(path, headers=LOCAL_HEADERS)
        assert response.status_code in {404, 405}, f"Unexpected route: {method.upper()} {path}"


def test_public_read_uses_only_local_seed_and_public_events_accept_public_mode(api_client, public_organizations, monkeypatch):
    def reject_network(*_args, **_kwargs):
        raise AssertionError("Public endpoints must not fetch live data")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    organization_id, _ = public_organizations
    assert api_client.get("/api/v1/public-organizations", headers={"host": "127.0.0.1"}).status_code == 200
    assert api_client.get(f"/api/v1/public-organizations/{organization_id}", headers={"host": "127.0.0.1"}).status_code == 200

    response = api_client.post(
        "/api/v1/events/interactions",
        json={
            "event_type": "public.organization_opened",
            "demo_role": "analysis",
            "resource_id": str(organization_id),
            "data_mode": "public",
        },
        headers=LOCAL_HEADERS,
    )
    assert response.status_code == 201
    assert response.json()["parameters"] == {"resource_id": str(organization_id), "data_mode": "public"}

    selection = api_client.post(
        "/api/v1/events/interactions",
        json={"event_type": "public.mode_selected", "demo_role": "analysis", "data_mode": "public"},
        headers=LOCAL_HEADERS,
    )
    assert selection.status_code == 201
    assert selection.json()["parameters"] == {"data_mode": "public"}


def test_synthetic_interaction_cannot_be_logged_as_public(api_client, public_organizations):
    organization_id, _ = public_organizations
    response = api_client.post(
        "/api/v1/events/interactions",
        json={
            "event_type": "cards.opened",
            "demo_role": "analysis",
            "resource_id": str(organization_id),
            "data_mode": "public",
        },
        headers=LOCAL_HEADERS,
    )

    assert response.status_code == 422
