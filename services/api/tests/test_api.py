from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from aurashot_api.config import Settings, get_settings
from aurashot_api.main import app, get_store
from aurashot_api.store import InMemoryProjectStore

REPO = Path(__file__).resolve().parents[3]
TEMPLATE: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())

ALICE = {"Authorization": "Bearer dev:alice"}
BOB = {"Authorization": "Bearer dev:bob"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    store = InMemoryProjectStore()
    app.dependency_overrides[get_settings] = lambda: Settings(env="dev", dev_auth=True)
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_is_public(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_auth_required(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/v1/projects", headers=headers).status_code == 401


def test_auth_fails_closed_without_dev_auth() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(env="dev", dev_auth=False)
    try:
        assert TestClient(app).get("/v1/projects", headers=ALICE).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_dev_auth_refused_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AURASHOT_API_ENV", "prod")
    monkeypatch.setenv("AURASHOT_API_DEV_AUTH", "true")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        get_settings()
    get_settings.cache_clear()


def test_create_and_get(client: TestClient) -> None:
    r = client.post("/v1/projects", json=TEMPLATE, headers=ALICE)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    got = client.get(f"/v1/projects/{pid}", headers=ALICE)
    assert got.status_code == 200
    assert got.json()["project"]["id"] == pid


def test_invalid_project_rejected(client: TestClient) -> None:
    bad = {**TEMPLATE, "layers": [{**TEMPLATE["layers"][0], "endMs": 999_999}]}
    r = client.post("/v1/projects", json=bad, headers=ALICE)
    assert r.status_code == 422
    assert r.json()["detail"][0]["code"] == "LAYER_TIME"


def test_idor_other_user_gets_404(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=TEMPLATE, headers=ALICE).json()["id"]
    assert client.get(f"/v1/projects/{pid}", headers=BOB).status_code == 404
    assert client.get("/v1/projects", headers=BOB).json()["items"] == []


def test_delete_my_data(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=TEMPLATE, headers=ALICE).json()["id"]
    client.post("/v1/projects", json=TEMPLATE, headers=BOB)
    r = client.delete("/v1/me/data", headers=ALICE)
    assert r.json()["deletedProjects"] == 1
    assert client.get(f"/v1/projects/{pid}", headers=ALICE).status_code == 404
    assert len(client.get("/v1/projects", headers=BOB).json()["items"]) == 1
