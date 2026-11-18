"""Firebase sign-in (ADR 0005): email + password with a verified email, or Google; App Check on
every call; fail closed. A fake verifier stands in for Google's (no network in tests)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from copycut_api.auth import Claims, get_verifier
from copycut_api.config import Settings, get_settings
from copycut_api.main import app, get_store
from copycut_api.store import InMemoryProjectStore

REPO = Path(__file__).resolve().parents[3]
TOKENS = {
    "google-ana": Claims("ana", "google.com", True),
    "pw-ben-verified": Claims("ben", "password", True),
    "pw-cy-unverified": Claims("cy", "password", False),
    "anon-dan": Claims("dan", "anonymous", False),
}
APP_TOKEN = "app-ok"  # noqa: S105 - a fake App Check token for the fake verifier
APP_OK = {"X-Firebase-AppCheck": APP_TOKEN}


class FakeVerifier:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def id_token(self, token: str) -> Claims | None:
        return TOKENS.get(token)

    def app_check(self, token: str) -> bool:
        return token == APP_TOKEN

    def delete_account(self, uid: str) -> None:
        self.deleted.append(uid)


@pytest.fixture
def fake() -> Iterator[FakeVerifier]:
    verifier = FakeVerifier()
    store = InMemoryProjectStore()
    app.dependency_overrides[get_settings] = lambda: Settings(env="prod")
    app.dependency_overrides[get_verifier] = lambda: verifier
    app.dependency_overrides[get_store] = lambda: store
    yield verifier
    app.dependency_overrides.clear()


def _get(token: str, headers: dict[str, str] | None = APP_OK) -> int:
    auth = {"Authorization": f"Bearer {token}", **(headers or {})}
    return TestClient(app).get("/v1/projects", headers=auth).status_code


def test_google_and_verified_email_accounts_get_in(fake: FakeVerifier) -> None:
    assert _get("google-ana") == 200
    assert _get("pw-ben-verified") == 200


def test_an_unverified_email_is_told_to_verify(fake: FakeVerifier) -> None:
    r = TestClient(app).get(
        "/v1/projects", headers={"Authorization": "Bearer pw-cy-unverified", **APP_OK}
    )
    assert r.status_code == 403 and r.json()["detail"] == "email_not_verified"


@pytest.mark.parametrize("token", ["anon-dan", "forged", "dev:alice"])
def test_other_sign_ins_bad_tokens_and_dev_tokens_are_refused(
    fake: FakeVerifier, token: str
) -> None:
    assert _get(token) == 401  # dev tokens only work with dev_auth in env == "dev"


@pytest.mark.parametrize("headers", [None, {"X-Firebase-AppCheck": "tampered"}])
def test_app_check_is_required(fake: FakeVerifier, headers: dict[str, str] | None) -> None:
    assert _get("google-ana", headers) == 401


def test_without_firebase_configured_nothing_gets_in() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(env="prod")
    try:  # the real get_verifier: no project id → no verifier → fail closed
        assert _get("google-ana") == 401
    finally:
        app.dependency_overrides.clear()


def test_app_check_cannot_be_turned_off_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COPYCUT_API_ENV", "prod")
    monkeypatch.setenv("COPYCUT_API_REQUIRE_APP_CHECK", "false")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="require_app_check"):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_delete_my_account_removes_projects_and_the_account(fake: FakeVerifier) -> None:
    client = TestClient(app)
    headers = {"Authorization": "Bearer google-ana", **APP_OK}
    project = json.loads((REPO / "templates/himachal_v1.json").read_text())
    assert client.post("/v1/projects", headers=headers, json=project).status_code == 201
    r = client.delete("/v1/me", headers=headers)
    assert r.status_code == 202 and r.json()["accountDeleted"] is True
    assert r.json()["deletedProjects"] == 1
    assert fake.deleted == ["ana"]


def test_missing_server_credentials_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The revocation check needs Google credentials; without them: 401, never a 500."""
    import firebase_admin
    from firebase_admin import auth
    from google.auth.exceptions import DefaultCredentialsError

    from copycut_api.auth import FirebaseVerifier

    monkeypatch.setattr(firebase_admin, "initialize_app", lambda **_: object())

    def no_credentials(*_: object, **__: object) -> None:
        raise DefaultCredentialsError("no credentials")

    monkeypatch.setattr(auth, "verify_id_token", no_credentials)
    assert FirebaseVerifier("p").id_token("token") is None


def test_revocation_check_cannot_be_turned_off_outside_dev(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COPYCUT_API_ENV", "prod")
    monkeypatch.setenv("COPYCUT_API_CHECK_REVOKED", "false")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="check_revoked"):
            get_settings()
    finally:
        get_settings.cache_clear()
