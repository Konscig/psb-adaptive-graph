from fastapi.testclient import TestClient

from app.main import create_app


def test_meta_reports_versions_and_seed_availability_without_loading_data() -> None:
    client = TestClient(create_app(run_startup_tasks=False))

    response = client.get(
        "/api/v1/meta",
        headers={"host": "127.0.0.1"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["api_version"] == "v1"
    assert payload["application_version"]
    assert set(payload["seed_packages"]) == {"synthetic", "public"}
    assert all("available" in item for item in payload["seed_packages"].values())
