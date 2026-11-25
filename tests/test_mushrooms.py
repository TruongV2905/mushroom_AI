from fastapi.testclient import TestClient


def create_one(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/mushrooms", json={"code": "LC-001", "name": "Nam linh chi"}
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_mushroom_crud(client: TestClient) -> None:
    created = create_one(client)
    assert created["code"] == "LC-001"
    assert created["stage"] == "UNKNOWN"
    mushroom_id = created["id"]

    single = client.get(f"/api/v1/mushrooms/{mushroom_id}")
    assert single.status_code == 200
    assert single.json()["name"] == "Nam linh chi"

    listing = client.get("/api/v1/mushrooms?page=1&size=10")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert len(listing.json()["items"]) == 1

    changed = client.patch(
        f"/api/v1/mushrooms/{mushroom_id}",
        json={"stage": "FRUITING", "description": "Sample bag"},
    )
    assert changed.status_code == 200
    assert changed.json()["stage"] == "FRUITING"

    removed = client.delete(f"/api/v1/mushrooms/{mushroom_id}")
    assert removed.status_code == 204
    assert client.get(f"/api/v1/mushrooms/{mushroom_id}").status_code == 404


def test_duplicate_code_is_conflict(client: TestClient) -> None:
    create_one(client)
    response = client.post(
        "/api/v1/mushrooms", json={"code": "LC-001", "name": "Another bag"}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_CODE"


def test_validation_returns_422(client: TestClient) -> None:
    response = client.post(
        "/api/v1/mushrooms", json={"code": "bad spaces", "name": ""}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_missing_mushroom(client: TestClient) -> None:
    response = client.get("/api/v1/mushrooms/999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "MUSHROOM_NOT_FOUND"


def test_update_does_not_accept_null_name(client: TestClient) -> None:
    created = create_one(client)
    response = client.patch(f"/api/v1/mushrooms/{created['id']}", json={"name": None})
    assert response.status_code == 422


def test_configured_api_key_protects_writes(client: TestClient) -> None:
    from app.core.config import Settings, get_settings
    from app.main import app

    app.dependency_overrides[get_settings] = lambda: Settings(api_key="test-secret")
    payload = {"code": "LC-SEC", "name": "Private bag"}
    assert client.post("/api/v1/mushrooms", json=payload).status_code == 401
    allowed = client.post(
        "/api/v1/mushrooms", json=payload, headers={"X-API-Key": "test-secret"}
    )
    assert allowed.status_code == 201
