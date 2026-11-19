"""Authentication (ADR 0005). Every route except /healthz depends on `current_user`. Fail closed.

Accounts are Firebase Authentication: email + password (the email must be verified; Firebase
sends the verification and password-reset emails, we never see passwords) and Google sign-in.
Each call carries the Firebase ID token (`Authorization: Bearer <token>`) and an App Check token
(`X-Firebase-AppCheck`, Play Integrity on Android). The user id is Firebase's `uid`.

Dev only: `Bearer dev:<user_id>` when `dev_auth` is on (refused outside env == "dev").
Tokens are never logged.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass
from functools import cache
from typing import Annotated, Any, Protocol

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings, get_settings

_bearer = HTTPBearer(auto_error=False)
_DEV_TOKEN = re.compile(r"^dev:([A-Za-z0-9_\-]{1,64})$")
PROVIDERS = frozenset({"password", "google.com"})  # email + password, Google sign-in


@dataclass(frozen=True, slots=True)
class User:
    id: str


@dataclass(frozen=True, slots=True)
class Claims:
    uid: str
    provider: str  # Firebase's sign_in_provider
    email_verified: bool


class Verifier(Protocol):
    def id_token(self, token: str) -> Claims | None:
        """The token's claims if it is a valid, unexpired, unrevoked ID token for our project."""
        ...

    def app_check(self, token: str) -> bool:
        """True if the App Check token is valid for our project."""
        ...

    def delete_account(self, uid: str) -> None: ...


class FirebaseVerifier:
    """Production verifier: Google's Admin SDK checks signatures against Google's public keys.
    Credentials come from the runtime's service account (never from the repo)."""

    def __init__(self, project_id: str, check_revoked: bool = True) -> None:
        import firebase_admin

        self._app = firebase_admin.initialize_app(options={"projectId": project_id}, name="copycut")
        self._revoked = check_revoked

    def id_token(self, token: str) -> Claims | None:
        from firebase_admin import auth, exceptions
        from google.auth.exceptions import GoogleAuthError

        try:
            c: dict[str, Any] = auth.verify_id_token(
                token, app=self._app, check_revoked=self._revoked
            )
        except (ValueError, exceptions.FirebaseError, GoogleAuthError):
            # invalid, expired, revoked, disabled, Google unreachable, or no server credentials
            # for the revocation check: fail closed
            return None
        provider = str(c.get("firebase", {}).get("sign_in_provider", ""))
        return Claims(str(c["uid"]), provider, bool(c.get("email_verified", False)))

    def app_check(self, token: str) -> bool:
        from firebase_admin import app_check, exceptions

        try:
            app_check.verify_token(token, app=self._app)
        except (ValueError, exceptions.FirebaseError):
            return False
        return True

    def delete_account(self, uid: str) -> None:
        from firebase_admin import auth

        with contextlib.suppress(auth.UserNotFoundError):  # already gone: deleting is idempotent
            auth.delete_user(uid, app=self._app)


@cache
def _firebase(project_id: str, check_revoked: bool) -> FirebaseVerifier:
    return FirebaseVerifier(project_id, check_revoked)


def get_verifier(settings: Annotated[Settings, Depends(get_settings)]) -> Verifier | None:
    """None when Firebase is not configured: then only dev tokens can pass (fail closed)."""
    if not settings.firebase_project_id:
        return None
    return _firebase(settings.firebase_project_id, settings.check_revoked)


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
    verifier: Annotated[Verifier | None, Depends(get_verifier)],
    app_check: Annotated[str | None, Header(alias="X-Firebase-AppCheck")] = None,
) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "unauthorized")
    if creds is None:
        raise unauthorized
    if settings.dev_auth:
        m = _DEV_TOKEN.match(creds.credentials)
        if m:
            return User(id=m.group(1))
    if verifier is None:
        raise unauthorized
    claims = verifier.id_token(creds.credentials)
    if claims is None or claims.provider not in PROVIDERS:
        raise unauthorized
    if claims.provider == "password" and not claims.email_verified:
        # the app shows "check your inbox"; Firebase sends the verification email
        raise HTTPException(status.HTTP_403_FORBIDDEN, "email_not_verified")
    if settings.require_app_check and (app_check is None or not verifier.app_check(app_check)):
        raise unauthorized
    return User(id=claims.uid)


CurrentUser = Annotated[User, Depends(current_user)]
