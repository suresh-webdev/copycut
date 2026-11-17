"""Authentication. Every route except /healthz depends on `current_user`.

Production token verification (Firebase/Identity Platform ID tokens + App Check) is not wired
yet; until it is, non-dev requests are rejected. Fail closed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings, get_settings

_bearer = HTTPBearer(auto_error=False)
_DEV_TOKEN = re.compile(r"^dev:([A-Za-z0-9_\-]{1,64})$")


@dataclass(frozen=True, slots=True)
class User:
    id: str


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "unauthorized")
    if creds is None:
        raise unauthorized
    if settings.dev_auth:
        m = _DEV_TOKEN.match(creds.credentials)
        if m:
            return User(id=m.group(1))
    # TODO(phase-3): verify ID token + App Check token.
    raise unauthorized


CurrentUser = Annotated[User, Depends(current_user)]
