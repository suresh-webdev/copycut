"""Every route, found from the app itself, is authenticated and owner-only (roadmap §6).

Per-feature tests check behaviour; this one fails when a new route is added without auth or
without an owner check, so coverage does not depend on someone remembering to write the test.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from copycut_api.config import Settings, get_settings
from copycut_api.main import app, get_store
from copycut_api.store import InMemoryProjectStore

REPO = Path(__file__).resolve().parents[3]
TEMPLATE: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())
ALICE = {"Authorization": "Bearer dev:alice"}
BOB = {"Authorization": "Bearer dev:bob"}
# Static pages with no user data. /dev/editor is the dev editor's HTML (a browser loads it without
# a Bearer token; every call it makes is authenticated) and answers 404 outside dev.
PUBLIC = {"/healthz", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json", "/dev/editor"}


def _routes() -> list[tuple[str, str]]:
    return sorted(
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in route.methods - {"HEAD", "OPTIONS"}
    )


@pytest.fixture
def client() -> Iterator[TestClient]:
    store = InMemoryProjectStore()
    app.dependency_overrides[get_settings] = lambda: Settings(env="dev", dev_auth=True)
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize(("method", "path"), [r for r in _routes() if r[1] not in PUBLIC])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_every_route_needs_a_valid_sign_in(
    client: TestClient, method: str, path: str, headers: dict[str, str]
) -> None:
    url = re.sub(r"\{[^}]+\}", "x", path)
    assert client.request(method, url, headers=headers).status_code == 401


@pytest.mark.parametrize(("method", "path"), [r for r in _routes() if "{project_id}" in r[1]])
def test_every_project_route_hides_another_users_project(
    client: TestClient, method: str, path: str
) -> None:
    project = client.post("/v1/projects", headers=ALICE, json=TEMPLATE).json()["id"]
    url = path.replace("{project_id}", project)
    assert client.request(method, url, headers=BOB, json={}).status_code == 404
    assert client.get(f"/v1/projects/{project}", headers=ALICE).status_code == 200
