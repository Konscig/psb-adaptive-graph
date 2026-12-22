from fastapi import Body
from fastapi.testclient import TestClient

from app.main import create_app


def build_test_app():
    app = create_app(run_startup_tasks=False)

    @app.post("/__test__/mutation")
    async def mutation() -> dict[str, bool]:
        return {"accepted": True}

    @app.post("/__test__/validate")
    async def validate_payload(value: int = Body(embed=True)) -> dict[str, int]:
        return {"value": value}

    return app


def local_headers(**extra: str) -> dict[str, str]:
    return {
        "host": "127.0.0.1",
        "origin": "http://127.0.0.1:8000",
        **extra,
    }


def test_non_loopback_host_is_rejected() -> None:
    client = TestClient(build_test_app())

    response = client.get("/health", headers={"host": "demo.example.com"})

    assert response.status_code == 403


def test_cross_origin_mutation_is_rejected() -> None:
    client = TestClient(build_test_app())

    response = client.post(
        "/__test__/mutation",
        headers=local_headers(origin="https://attacker.example"),
    )

    assert response.status_code == 403


def test_missing_origin_on_mutation_is_rejected() -> None:
    client = TestClient(build_test_app())

    response = client.post("/__test__/mutation", headers={"host": "127.0.0.1"})

    assert response.status_code == 403


def test_same_origin_mutation_reaches_application() -> None:
    client = TestClient(build_test_app())

    response = client.post("/__test__/mutation", headers=local_headers())

    assert response.status_code == 200
    assert response.json() == {"accepted": True}


def test_validation_errors_use_stable_error_envelope() -> None:
    client = TestClient(build_test_app())

    response = client.post(
        "/__test__/validate",
        headers=local_headers(),
        json={"value": "not-an-integer"},
    )

    assert response.status_code == 422
    payload = response.json()
    assert payload["error"]["code"] == "VALIDATION_ERROR"
    assert payload["error"]["message"]
    assert payload["error"]["details"]


def test_unknown_json_field_uses_validation_error_envelope() -> None:
    client = TestClient(build_test_app())

    response = client.post(
        "/__test__/validate",
        headers=local_headers(),
        json={"value": 7, "unexpected": "field"},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_query_parameter_uses_validation_error_envelope() -> None:
    client = TestClient(build_test_app())

    response = client.post(
        "/__test__/mutation?unexpected=field",
        headers=local_headers(),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
