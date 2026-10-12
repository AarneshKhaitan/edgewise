"""The fail-closed authentication boundary (Record 2.4).

Not Clerk: Clerk is Phase 10, and replaces only the Verifier. Route code and the contract do not
change when it does. What this module guarantees now:

  * EDGEWISE_AUTH_MODE=required is the default. With no verifier configured a protected route
    answers 501 not_implemented -- never 200. Nothing ships anonymously while claiming to be
    protected.
  * EDGEWISE_AUTH_MODE=disabled serves the routes anonymously, as a fixed development identity.
    Settings refuse it outside development at startup (core/config.py).
  * A provisioned analyst is needed for data. A valid token whose profile does not exist or is
    not yet usable is `pending`: denied protected data (403), not told to retry (PROC-04, SEC-08).
  * Privilege is as the SERVER sees it. Nothing here reads a client-asserted flag (SEC-02).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.api.errors import forbidden, not_implemented, unauthenticated
from app.core.config import Settings


@dataclass(frozen=True)
class Principal:
    user_id: str | None
    display_name: str | None
    provisioned: bool
    privileged: bool = False


class AuthError(Exception):
    """The token did not verify. The reason stays out of the response."""


class Verifier(Protocol):
    def verify(self, token: str) -> Principal: ...


DEV_IDENTITIES = {
    "analyst": Principal("user_dev_analyst", "Development Analyst", provisioned=True),
    "privileged": Principal(
        "user_dev_admin", "Development Admin", provisioned=True, privileged=True
    ),
    "pending": Principal(None, None, provisioned=False),
}


def bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def resolve_principal(
    settings: Settings, verifier: Verifier | None, authorization: str | None
) -> Principal:
    if settings.auth_mode == "disabled":
        return DEV_IDENTITIES[settings.dev_identity]
    if verifier is None:  # required, nothing to verify with: deny, loudly
        raise not_implemented("Authentication is required but no verifier is configured.")
    token = bearer_token(authorization)
    if token is None:
        raise unauthenticated()
    try:
        return verifier.verify(token)
    except AuthError:
        raise unauthenticated() from None


def require_provisioned(principal: Principal) -> Principal:
    if not principal.provisioned:
        raise forbidden()
    return principal


def require_privileged(principal: Principal) -> Principal:
    if not principal.provisioned or not principal.privileged:
        raise forbidden()  # reveals nothing about whether the resource exists (SEC-03)
    return principal
